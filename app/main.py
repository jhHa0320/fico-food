# -*- coding: utf-8 -*-
"""장부 이미지 -> 엑셀 변환 서버. 화면(static/)은 그대로 서비스하고 /api/transcribe 만 서버가 처리한다.

비용이 나가는 API 이므로 (1) 접속 코드, (2) IP별·전체 분당 한도, (3) 하루 전체 한도, (4) 코드 무차별 대입 차단을 둔다.
접속자 IP 는 프록시 헤더(X-Forwarded-For)에서 오므로 위조될 수 있다. 그래서 IP별 한도는 보조 수단이고,
IP 와 무관한 전체 한도(틀린 코드 횟수, 분당 요청 수, 하루 쪽 수)가 실제 상한이다.
업로드 본문은 접속 코드와 크기를 확인한 뒤에야 읽는다.
설정은 모두 환경변수: ANTHROPIC_API_KEY, APP_PASSWORD, MODEL, DAILY_LIMIT, RATE_PER_MIN, GLOBAL_RATE_PER_MIN
"""
import asyncio
import hmac
import ipaddress
import logging
import os
import threading
import time
from collections import deque
from urllib.parse import unquote
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from . import extract

log = logging.getLogger("ledger")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

KST = timezone(timedelta(hours=9))
FAIL_LIMIT = 8            # 틀린 접속 코드 허용 횟수
FAIL_WINDOW = 600         # 초 (10분)
GLOBAL_FAIL_LIMIT = 30    # 10분 동안 전체에서 틀린 코드가 이만큼이면, 틀린 코드는 잠시 모두 거절한다 (맞는 코드는 통과)
FORM_OVERHEAD = 64 * 1024  # multipart 경계·헤더 여유
LOCKED_DELAY = 1.0        # 잠금 중 틀린 코드에 답하기 전 기다리는 초
MAX_TRACKED_IPS = 5000    # IP별 기록이 이보다 많아지면 오래된 것부터 지운다 (메모리 보호)
DEFAULT_DAILY_LIMIT = 20
_lock = threading.Lock()
_hits: dict[str, deque] = {}   # IP별 최근 요청 시각
_fails: dict[str, deque] = {}  # IP별 최근 실패 시각
_all_hits: deque = deque()                     # 전체 최근 요청 시각
_all_fails: deque = deque()                    # 전체 최근 실패 시각
_daily = {"date": "", "count": 0}

app = FastAPI(title="장부 엑셀 변환", docs_url=None, redoc_url=None, openapi_url=None)

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    return response


if 0 < len(os.environ.get("APP_PASSWORD", "")) < 16:
    log.warning("APP_PASSWORD 가 16자보다 짧습니다. 추측하기 어려운 긴 코드로 바꾸는 것을 권합니다.")


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def reset_limits():
    """테스트용: 메모리의 한도 기록을 모두 지운다."""
    with _lock:
        _hits.clear(); _fails.clear(); _all_hits.clear(); _all_fails.clear(); _daily.update(date="", count=0)


def _prune(dq: deque, window: float, now: float):
    while dq and now - dq[0] > window:
        dq.popleft()


def _recent(store: dict, ip: str, window: float, now: float) -> deque:
    """그 IP 의 최근 기록(오래된 것은 지움). 새 deque 는 만들지 않는다 (위조 IP 로 메모리가 늘지 않게)."""
    dq = store.get(ip)
    if dq is None:
        return deque()
    _prune(dq, window, now)
    if not dq:
        del store[ip]
    return dq


def _remember(store: dict, ip: str, now: float, window: float):
    dq = store.get(ip)
    if dq is None:
        if len(store) >= MAX_TRACKED_IPS:  # 오래된 기록을 지워 크기를 묶어 둔다
            for k in [k for k, v in store.items() if not v or now - v[-1] > window]:
                del store[k]
            while len(store) >= MAX_TRACKED_IPS:
                del store[next(iter(store))]
        dq = store[ip] = deque()
    dq.append(now)


def _valid_ip(v: str) -> str | None:
    try:
        return str(ipaddress.ip_address(v.strip()))
    except ValueError:
        return None


def _client_ip(request: Request) -> str:
    """접속자 IP. Render 는 Cloudflare 뒤에 있고, X-Forwarded-For 는 접속자가 보낸 값 뒤에 덧붙이기만 하므로
    맨 앞 값은 위조될 수 있다. Cloudflare 가 넣는 헤더 → X-Forwarded-For 의 맨 뒤(가장 가까운 프록시가 붙인 값) 순서로 쓴다.
    IP 모양이 아니면 버린다. (IP별 한도는 보조 수단이고, 실제 상한은 전체 한도다.)"""
    h = request.headers
    for name in ("cf-connecting-ip", "true-client-ip"):
        ip = _valid_ip(h.get(name, ""))
        if ip:
            return ip
    xff = [x for x in h.get("x-forwarded-for", "").split(",") if x.strip()]
    if xff:
        ip = _valid_ip(xff[-1])
        if ip:
            return ip
    return (_valid_ip(request.client.host) if request.client else None) or "unknown"


def _access_code(request: Request) -> str:
    """화면은 코드를 encodeURIComponent 로 보낸다 (한글 코드도 헤더로 보낼 수 있게)."""
    return unquote(request.headers.get("x-access-code", ""))


async def _check_access(ip: str, code: str):
    """접속 코드를 확인한다. 틀린 횟수가 많으면 잠시 막는다."""
    password = os.environ.get("APP_PASSWORD", "")
    if not password:
        raise HTTPException(503, "서버에 접속 코드가 설정되지 않았습니다. 관리자에게 알려 주세요.")
    now = time.time()
    locked_msg = "접속 코드를 여러 번 틀려 잠시 막혔습니다. 10분 뒤 다시 시도해 주세요."
    with _lock:
        ip_fails = len(_recent(_fails, ip, FAIL_WINDOW, now))
        _prune(_all_fails, FAIL_WINDOW, now)
        global_locked = len(_all_fails) >= GLOBAL_FAIL_LIMIT
    if hmac.compare_digest(code.encode("utf-8"), password.encode("utf-8")):
        # 잠금 중이어도 맞는 코드는 통과한다. 여러 사람이 같은 IP 로 보이거나(프록시) 남이 틀린 코드를 퍼부어도
        # 사용자가 막히지 않게 하기 위해서다. 무차별 대입은 긴 접속 코드(16자 이상)와 잠금 중 지연으로 막는다.
        return
    with _lock:
        _remember(_fails, ip, now, FAIL_WINDOW)
        if not global_locked:
            _all_fails.append(now)
    if ip_fails >= FAIL_LIMIT or global_locked:
        log.warning("access locked ip=%s ip_fails=%s global=%s", ip, ip_fails, global_locked)
        await asyncio.sleep(LOCKED_DELAY)  # 잠금 중 틀린 시도는 느리게 답한다 (다른 요청은 멈추지 않음)
        raise HTTPException(429, locked_msg)
    log.info("access denied ip=%s", ip)  # 입력한 코드는 남기지 않는다
    raise HTTPException(401, "접속 코드가 맞지 않습니다.")


def _refund_quota():
    """비용이 나가지 않은 실패는 하루 사용량에서 돌려준다."""
    with _lock:
        if _daily["count"] > 0:
            _daily["count"] -= 1


def _check_quota(ip: str):
    now = time.time()
    today = datetime.now(KST).strftime("%Y-%m-%d")
    per_min = _int_env("RATE_PER_MIN", 6)
    global_per_min = _int_env("GLOBAL_RATE_PER_MIN", 20)
    daily_limit = _int_env("DAILY_LIMIT", DEFAULT_DAILY_LIMIT)
    with _lock:
        if _daily["date"] != today:
            _daily.update(date=today, count=0)
        if _daily["count"] >= daily_limit:
            raise HTTPException(429, f"오늘 사용 한도({daily_limit}쪽)에 도달했습니다. 내일 다시 이용해 주세요.")
        ip_hits = len(_recent(_hits, ip, 60, now))
        _prune(_all_hits, 60, now)
        if ip_hits >= per_min or len(_all_hits) >= global_per_min:
            raise HTTPException(429, "요청이 너무 잦습니다. 1분 뒤 다시 시도해 주세요.")
        _remember(_hits, ip, now, 60)
        _all_hits.append(now)
        _daily["count"] += 1


@app.get("/healthz")
def healthz():
    return {"ok": True}


async def _read_upload(request: Request) -> bytes:
    """접속 코드 확인 뒤에 호출한다. 본문 크기를 먼저 보고, 파일 하나만 받는다."""
    try:
        length = int(request.headers.get("content-length", ""))
    except ValueError:
        raise HTTPException(411, "파일 크기를 알 수 없습니다. 화면에서 다시 올려 주세요.")
    if length > extract.MAX_UPLOAD_BYTES + FORM_OVERHEAD:
        raise HTTPException(413, "이미지가 너무 큽니다 (10MB 이하).")
    try:
        form = await request.form(max_files=1, max_fields=2)
    except Exception:
        raise HTTPException(400, "올린 파일을 읽지 못했습니다. 화면에서 다시 올려 주세요.")
    try:
        f = form.get("file")
        if not isinstance(f, UploadFile):
            raise HTTPException(400, "이미지 파일이 없습니다. 사진을 골라 다시 올려 주세요.")
        if (f.content_type or "").lower() not in extract.ALLOWED_TYPES:
            raise HTTPException(400, "PNG, JPG, WebP 이미지만 올릴 수 있습니다.")
        data = await f.read(extract.MAX_UPLOAD_BYTES + 1)
        if len(data) > extract.MAX_UPLOAD_BYTES:
            raise HTTPException(413, "이미지가 너무 큽니다 (10MB 이하).")
        return data
    finally:
        await form.close()


@app.post("/api/check-code")
async def check_code(request: Request):
    """접속 코드만 확인한다 (모델 호출 없음, 비용 없음). 틀린 횟수 잠금은 변환과 똑같이 적용된다."""
    await _check_access(_client_ip(request), _access_code(request))
    return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})


@app.post("/api/transcribe")
async def transcribe(request: Request):
    ip = _client_ip(request)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "서버에 API 키가 설정되지 않았습니다. 관리자에게 알려 주세요.")
    await _check_access(ip, _access_code(request))
    data = await _read_upload(request)
    _check_quota(ip)
    t0 = time.time()
    try:
        skip = request.headers.get("x-skip-check") == "1"  # 「그래도 읽기」: 사전 검사 없이 바로 읽는다
        result = await run_in_threadpool(extract.extract_rows, data, skip)
    except extract.ExtractError as e:
        if not e.billed:
            _refund_quota()
        log.info("transcribe fail ip=%s status=%s ref=%s billed=%s bytes=%s", ip, e.status, e.ref or "-", e.billed, len(data))
        raise HTTPException(e.status, e.message, headers={"X-Reason": e.reason} if e.reason else None)
    except Exception:
        ref = extract.new_ref()  # 모델 호출 뒤에 났을 수도 있으므로 사용량은 돌려주지 않는다
        log.exception("transcribe unexpected ref=%s ip=%s bytes=%s", ref, ip, len(data))
        raise HTTPException(500, f"알 수 없는 오류로 변환하지 못했습니다. 관리자에게 오류 번호 {ref}를 알려 주세요.")
    u = result.get("usage", {})
    usd = extract.cost_usd(result.get("model") or "", u.get("input_tokens"), u.get("output_tokens"))
    krw = usd * _int_env("KRW_PER_USD", 1400)
    pre = result.get("precheck_usd") or 0.0
    log.info("transcribe ok ip=%s rows=%s in=%s out=%s cost=$%.4f (약 %.0f원) precheck=$%.5f today=%s/%s sec=%.1f", ip,
             len(result["rows"]), u.get("input_tokens"), u.get("output_tokens"), usd, krw, pre,
             _daily["count"], _int_env("DAILY_LIMIT", DEFAULT_DAILY_LIMIT), time.time() - t0)
    # 모델 이름·토큰 수는 로그에만 남기고 화면에는 보내지 않는다
    return JSONResponse({"rows": result["rows"], "meta": result["meta"]}, headers={"Cache-Control": "no-store"})


STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
