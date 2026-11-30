# -*- coding: utf-8 -*-
"""장부 이미지 -> 엑셀 변환 서버. 화면(static/)은 그대로 서비스하고 /api/transcribe 만 서버가 처리한다.

비용이 나가는 API 이므로 (1) 접속 코드, (2) IP별 분당 한도, (3) 하루 전체 한도, (4) 코드 무차별 대입 차단을 둔다.
설정은 모두 환경변수: ANTHROPIC_API_KEY, APP_PASSWORD, MODEL, DAILY_LIMIT, RATE_PER_MIN
"""
import hmac
import logging
import os
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import extract

log = logging.getLogger("ledger")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

KST = timezone(timedelta(hours=9))
FAIL_LIMIT = 8            # 틀린 접속 코드 허용 횟수
FAIL_WINDOW = 600         # 초 (10분)
_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)   # IP별 최근 요청 시각
_fails: dict[str, deque] = defaultdict(deque)  # IP별 최근 실패 시각
_daily = {"date": "", "count": 0}

app = FastAPI(title="장부 엑셀 변환", docs_url=None, redoc_url=None, openapi_url=None)


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def reset_limits():
    """테스트용: 메모리의 한도 기록을 모두 지운다."""
    with _lock:
        _hits.clear(); _fails.clear(); _daily.update(date="", count=0)


def _prune(dq: deque, window: float, now: float):
    while dq and now - dq[0] > window:
        dq.popleft()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _check_access(ip: str, code: str):
    """접속 코드를 확인한다. 틀린 횟수가 많으면 잠시 막는다."""
    password = os.environ.get("APP_PASSWORD", "")
    if not password:
        raise HTTPException(503, "서버에 접속 코드가 설정되지 않았습니다. 관리자에게 알려 주세요.")
    now = time.time()
    with _lock:
        _prune(_fails[ip], FAIL_WINDOW, now)
        if len(_fails[ip]) >= FAIL_LIMIT:
            raise HTTPException(429, "접속 코드를 여러 번 틀려 잠시 막혔습니다. 10분 뒤 다시 시도해 주세요.")
    if not hmac.compare_digest(code.encode("utf-8"), password.encode("utf-8")):
        with _lock:
            _fails[ip].append(now)
        raise HTTPException(401, "접속 코드가 맞지 않습니다.")


def _check_quota(ip: str):
    now = time.time()
    today = datetime.now(KST).strftime("%Y-%m-%d")
    per_min = _int_env("RATE_PER_MIN", 6)
    daily_limit = _int_env("DAILY_LIMIT", 150)
    with _lock:
        if _daily["date"] != today:
            _daily.update(date=today, count=0)
        if _daily["count"] >= daily_limit:
            raise HTTPException(429, f"오늘 사용 한도({daily_limit}쪽)에 도달했습니다. 내일 다시 이용해 주세요.")
        _prune(_hits[ip], 60, now)
        if len(_hits[ip]) >= per_min:
            raise HTTPException(429, "요청이 너무 잦습니다. 1분 뒤 다시 시도해 주세요.")
        _hits[ip].append(now)
        _daily["count"] += 1


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.post("/api/transcribe")
def transcribe(request: Request, file: UploadFile = File(...), x_access_code: str = Header(default="")):
    ip = _client_ip(request)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "서버에 API 키가 설정되지 않았습니다. 관리자에게 알려 주세요.")
    _check_access(ip, x_access_code)
    if (file.content_type or "").lower() not in extract.ALLOWED_TYPES:
        raise HTTPException(400, "PNG, JPG, WebP 이미지만 올릴 수 있습니다.")
    data = file.file.read(extract.MAX_UPLOAD_BYTES + 1)
    if len(data) > extract.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "이미지가 너무 큽니다 (10MB 이하).")
    _check_quota(ip)
    t0 = time.time()
    try:
        result = extract.extract_rows(data)
    except extract.ExtractError as e:
        log.info("transcribe fail ip=%s status=%s bytes=%s", ip, e.status, len(data))
        raise HTTPException(e.status, e.message)
    u = result.get("usage", {})
    log.info("transcribe ok ip=%s rows=%s in=%s out=%s sec=%.1f", ip, len(result["rows"]),
             u.get("input_tokens"), u.get("output_tokens"), time.time() - t0)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
