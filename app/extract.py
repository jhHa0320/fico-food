# -*- coding: utf-8 -*-
"""장부 이미지 -> 행(JSON) 변환. Anthropic API 호출은 이 파일에만 모아 둔다."""
import base64
import io
import json
import logging
import math
import os
import re
import secrets

from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_TYPES = {"image/png", "image/jpeg", "image/webp"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_LONG_EDGE = 2576          # 이보다 크면 줄여서 보낸다 (큰 이미지는 어차피 API에서 줄어든다)
MAX_BASE64_BYTES = 4_500_000  # API 이미지 5MB 제한 여유
MAX_PIXELS = 40_000_000       # 이보다 해상도가 크면 거부 (작은 파일로 메모리를 터뜨리는 이미지 방지)
DEFAULT_MODEL = "claude-sonnet-5-5"
# 사전 검사(장부 사진인지 먼저 확인)용 싼 모델. PRECHECK_MODEL 로 바꾸고, PRECHECK=off 로 끌 수 있다.
DEFAULT_PRECHECK_MODEL = "claude-haiku-5-5"
PRECHECK_EDGE = 1200          # 사전 검사에는 사진을 이 크기로 줄여 보낸다 (입력 토큰이 적어 훨씬 쌈)
# 100만 토큰당 달러 (입력, 출력). 로그에 비용을 찍는 용도. PRICE_IN, PRICE_OUT 환경변수로 바꿀 수 있다.
# 최신 가격: https://docs.claude.com/en/docs/about-claude/pricing
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
ROW_KEYS = ["date", "gubun", "account", "desc", "qty", "price", "amount", "tax", "txn", "paid", "balance"]
NUM_KEYS = {"qty", "price", "amount", "tax", "txn", "paid", "balance"}


log = logging.getLogger("ledger")


class ExtractError(Exception):
    """사용자에게 보여줄 수 있는 오류. status 는 HTTP 상태 코드.
    message 에는 내부 정보(외부 API 오류 원문, 키, 모델 이름 등)를 넣지 않는다. 자세한 내용은 로그에만 남기고
    화면에는 로그를 찾을 수 있는 오류 번호(ref)만 보여 준다. billed=True 는 모델 호출 비용이 이미 발생한 경우."""

    def __init__(self, status: int, message: str, *, ref: str | None = None, billed: bool = False,
                 reason: str | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.ref = ref
        self.billed = billed
        self.reason = reason  # 화면이 원인별로 다르게 행동해야 할 때만 쓴다 (예: "not_ledger")


def new_ref() -> str:
    """로그와 화면을 잇는 오류 번호. 무작위라 내부 정보를 담지 않는다."""
    return secrets.token_hex(3).upper()


_SECRET_RE = re.compile(r"(sk-ant-[A-Za-z0-9_\-]{4})[A-Za-z0-9_\-]*")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")


def safe_log(value, limit: int = 300) -> str:
    """로그에 넣기 전 정리: API 키 모양은 가리고, 줄바꿈 등 제어문자를 없애(로그 위조 방지) 길이를 자른다."""
    s = _SECRET_RE.sub(r"\1***", str(value))
    s = _CTRL_RE.sub(" ", s)
    return s[:limit]


MSG_CONFIG = "서버 설정 문제로 변환하지 못했습니다. 관리자에게 오류 번호 {ref}를 알려 주세요."
MSG_BUSY = "Claude 서버가 잠시 바쁘거나 연결이 불안정합니다. 1분쯤 뒤 다시 시도해 주세요. (오류 번호 {ref})"


PROMPT = "\n".join([
    "첨부한 이미지는 인쇄된 한국어 장부(거래 원장)의 한 쪽입니다. 이 쪽을 엑셀로 그대로 옮길 수 있도록 읽어서 save_rows 도구로 제출하세요.",
    "제출할 것:",
    "- title: 표 위에 인쇄된 장부 제목을 보이는 그대로 (띄어쓰기 포함, 예: '거 래 처 원 장'). 없으면 null.",
    "- header_lines: 제목과 표 사이(또는 표 위)에 인쇄된 글줄을 위에서 아래 순서로 한 줄씩 보이는 그대로 (거래처명, 기간, 사업자번호, 주소, 전화 등). 쪽 번호는 넣지 않습니다.",
    "- columns: 표 머리에 인쇄된 열 이름을 왼쪽부터 순서대로, label 은 보이는 그대로 쓰고 key 는 아래 행 키 중 같은 뜻인 것(없으면 null).",
    "- rows: 표의 모든 거래 행을 위에서 아래로 빠짐없이.",
    "- footer_rows: 표 아래쪽(또는 표 끝)에 인쇄된 합계·월계·누계 같은 줄을 한 줄에 하나씩, 각 줄은 columns 와 같은 개수의 칸으로 맞춰 (빈 칸은 null). 쪽 번호는 넣지 않습니다. 없으면 빈 목록.",
    "각 행의 키: date (날짜 YYYY-MM-DD 또는 null), gubun (구분: 출고/입금/반입 등 또는 null), account (계정과목 또는 null),",
    "desc (적요), qty (수량), price (단가), amount (금액), tax (세액), txn (거래금액), paid (결제액), balance (잔액).",
    "어느 키에도 맞지 않는 열이 있으면 그 행의 extra 에 {열 이름(label 과 같게): 값} 으로 넣습니다.",
    "규칙:",
    "1) 숫자는 쉼표 없는 숫자로 쓰고 음수는 음수로 씁니다. 비어 있는 칸과 표에 없는 열(예: 수량·단가·금액·세액이 없는 요약 장부)은 null입니다.",
    "2) 한 거래가 여러 줄이면 첫 줄에만 date, gubun, account, txn(또는 paid), balance가 있습니다. 이어지는 줄은 그 값들을 null로 둡니다.",
    "3) 쪽이 시작될 때 날짜 없이 이어지는 줄이 있으면 그대로 날짜 null로 옮깁니다.",
    "4) desc는 이미지에 보이는 글자를 한 글자씩 그대로 옮기고 추측하거나 고치지 마세요. 두 줄로 나뉜 적요는 한 줄로 이어 붙입니다.",
    "5) rows 에는 거래 행만 넣고, 제목·머리 글줄·합계 줄은 위의 title, header_lines, footer_rows 에 넣습니다.",
    "6) 모든 글자와 숫자는 이미지에 보이는 그대로 옮기고, 계산해서 채우거나 고치지 마세요.",
    "결과는 반드시 save_rows 도구를 한 번 호출해서 제출하고, 그 밖의 설명 글은 쓰지 마세요.",
])

PRECHECK_PROMPT = "\n".join([
    "첨부한 이미지가 '거래처 내역'(거래처별 거래 원장·거래 명세처럼 날짜, 적요, 금액, 잔액 등이 줄지어 인쇄된 장부 표)인지 판별하세요.",
    "장부 표가 일부만 보이거나 비스듬하거나 흐리거나 글자가 작아도 장부 표이면 YES 입니다.",
    "사람·풍경·음식·화면 캡처·장부가 아닌 일반 문서처럼 장부 표가 확실히 아닌 경우에만 NO 입니다. 애매하면 YES.",
    "YES 또는 NO 한 단어만 답하세요.",
])

# 일부 모델(예: claude-sonnet-5-5)은 tool_choice 의 "tool"/"any"(도구 강제)를 지원하지 않는다.
# 그래서 "auto" 로 두고 지시문으로 도구 사용을 요청한다. 모델이 글로 JSON 을 답하면 그것도 읽는다.
TOOL_CHOICE = {"type": "auto"}

_nullable = lambda t: {"type": [t, "null"]}
TOOL = {
    "name": "save_rows",
    "description": "장부 표에서 읽은 모든 행을 위에서 아래 순서로 제출한다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "rows": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "date": _nullable("string"), "gubun": _nullable("string"), "account": _nullable("string"),
                        "desc": _nullable("string"), "qty": _nullable("number"), "price": _nullable("number"),
                        "amount": _nullable("number"), "tax": _nullable("number"), "txn": _nullable("number"),
                        "paid": _nullable("number"), "balance": _nullable("number"),
                        "extra": {"type": "object", "additionalProperties": {"type": ["string", "number", "null"]}},
                    },
                    "required": ROW_KEYS,
                },
            },
            "title": _nullable("string"),
            "header_lines": {"type": "array", "items": {"type": "string"}},
            "columns": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"label": {"type": "string"}, "key": {"enum": ROW_KEYS + [None]}},
                    "required": ["label", "key"],
                },
            },
            "footer_rows": {"type": "array", "items": {"type": "array", "items": {"type": ["string", "number", "null"]}}},
        },
        "required": ["rows", "title", "header_lines", "columns", "footer_rows"],
    },
}


def prepare_image(data: bytes) -> tuple[str, str]:
    """업로드된 이미지를 검증하고 (media_type, base64) 로 돌려준다. 너무 크면 줄인다."""
    try:
        img = Image.open(io.BytesIO(data))  # 여기서는 머리 정보만 읽는다
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ExtractError(400, "이미지를 읽을 수 없습니다. PNG 또는 JPG 파일인지 확인해 주세요.")
    if img.format not in ("PNG", "JPEG", "MPO", "WEBP"):  # MPO: 휴대폰 JPEG(여러 장 묶음), 첫 장만 쓴다
        raise ExtractError(400, "PNG, JPG, WebP 이미지만 올릴 수 있습니다.")
    if img.width * img.height > MAX_PIXELS:
        raise ExtractError(413, "사진 해상도가 너무 큽니다. 크기를 줄여서 올려 주세요.")
    try:
        img.load()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ExtractError(400, "이미지를 읽을 수 없습니다. 파일이 손상되지 않았는지 확인해 주세요.")
    img = ImageOps.exif_transpose(img).convert("RGB")
    long_edge = max(img.size)
    if long_edge > MAX_LONG_EDGE:
        scale = MAX_LONG_EDGE / long_edge
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    media = "image/png"
    if len(buf.getvalue()) * 4 // 3 > MAX_BASE64_BYTES:  # 글자 선명도를 지키되 용량이 크면 JPEG
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        media = "image/jpeg"
    return media, base64.b64encode(buf.getvalue()).decode("ascii")


def _num(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v if v == v and abs(v) != float("inf") else None
    try:
        n = float(str(v).replace(",", "").replace("원", "").strip())
    except ValueError:
        return None
    return n if math.isfinite(n) else None  # "inf", "nan" 같은 글자는 숫자로 보지 않는다


def normalize_rows(raw) -> list[dict]:
    """모델 출력을 화면이 기대하는 형태로 맞춘다 (숫자·문자열 정리)."""
    out = []
    for r in raw or []:
        if not isinstance(r, dict):
            continue
        row = {}
        for k in ROW_KEYS:
            v = r.get(k)
            if k in NUM_KEYS:
                n = _num(v)
                row[k] = int(n) if n is not None and k not in ("qty", "price") and float(n).is_integer() else n
            else:
                s = None if v is None else str(v).strip()
                row[k] = s or None
        extra = r.get("extra")
        if isinstance(extra, dict) and extra:
            clean = {}
            for lk, lv in list(extra.items())[:META_LIMITS["columns"]]:
                label = str(lk).strip()[:META_LIMITS["label"]]
                if label:
                    clean[label] = _clean_cell(lv)
            if clean:
                row["extra"] = clean
        out.append(row)
    return out


META_LIMITS = {"text": 300, "lines": 20, "columns": 30, "footer": 20, "label": 60}


def _clean_text(v, limit):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v if v == v and abs(v) != float("inf") else None
    s = str(v).strip()
    return s[:limit] or None


def _clean_cell(v):
    """합계 줄·extra 칸: 숫자는 숫자로, 글자는 글자로 (모양을 바꾸지 않는다)."""
    return _clean_text(v, META_LIMITS["text"])


def normalize_meta(raw) -> dict:
    """제목·머리 글줄·열 이름·합계 줄을 정리한다. 형식이 이상하면 비운다 (화면은 기본 열로 보여 준다)."""
    raw = raw if isinstance(raw, dict) else {}
    title = _clean_text(raw.get("title"), 200)
    title = title if isinstance(title, str) else None
    lines = [x for x in (_clean_text(v, META_LIMITS["text"]) for v in (raw.get("header_lines") or [])
                         if isinstance(raw.get("header_lines"), list)) if isinstance(x, str)][:META_LIMITS["lines"]]
    # 열과 합계 줄 칸은 같은 자리끼리 맞아야 한다. 버리는 열(형식이 이상하거나 이름·키가 모두 없는 열)은 합계 줄에서도 같은 자리를 버린다.
    raw_cols = raw.get("columns") if isinstance(raw.get("columns"), list) else []
    cols, keep, seen = [], [], set()
    for idx, c in enumerate(raw_cols[:META_LIMITS["columns"]]):
        if not isinstance(c, dict):
            continue
        label = _clean_text(c.get("label"), META_LIMITS["label"])
        label = str(label) if label is not None else ""
        key = c.get("key") if c.get("key") in ROW_KEYS and c.get("key") not in seen else None
        if not label and not key:
            continue
        if key:
            seen.add(key)
        cols.append({"label": label, "key": key})
        keep.append(idx)
    footer = []
    for r in (raw.get("footer_rows") if isinstance(raw.get("footer_rows"), list) else [])[:META_LIMITS["footer"]]:
        if not isinstance(r, list):
            continue
        if cols:
            cells = [_clean_cell(r[i]) if i < len(r) else None for i in keep]
        else:
            cells = [_clean_cell(v) for v in r]
        if any(v is not None for v in cells):
            footer.append(cells)
    return {"title": title, "header_lines": lines, "columns": cols, "footer_rows": footer}


_client = None


def price_per_mtok(model: str) -> tuple[float, float]:
    pin, pout = PRICES.get(model, PRICES[DEFAULT_MODEL])
    try:
        return float(os.environ.get("PRICE_IN", pin)), float(os.environ.get("PRICE_OUT", pout))
    except ValueError:
        return pin, pout


def cost_usd(model: str, input_tokens, output_tokens) -> float:
    pin, pout = price_per_mtok(model)
    return (input_tokens or 0) * pin / 1e6 + (output_tokens or 0) * pout / 1e6


def _get_client():
    global _client
    if _client is None:
        import anthropic
        # ANTHROPIC_API_KEY 환경변수를 읽는다. 재시도는 1번만(재시도마다 비용이 날 수 있음).
        # 시간 제한은 넉넉히 10분 (글자가 많은 쪽은 출력이 길어 3분을 넘길 수 있다).
        _client = anthropic.Anthropic(max_retries=1, timeout=600.0)
    return _client


def call_model(media_type: str, image_b64: str) -> dict:
    """Claude 에게 이미지를 보내 행 목록을 받는다. 반환: {rows, usage, model}"""
    import anthropic
    model = os.environ.get("MODEL", DEFAULT_MODEL)
    try:
        resp = _get_client().messages.create(
            model=model,
            max_tokens=16000,
            tools=[TOOL],
            tool_choice=TOOL_CHOICE,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
                {"type": "text", "text": PROMPT},
            ]}],
        )
    except anthropic.APIStatusError as e:
        raise _api_error(e, model)
    except anthropic.APIConnectionError as e:
        ref = new_ref()
        log.warning("anthropic_error ref=%s kind=connection model=%s detail=%s", ref, safe_log(model, 60),
                    safe_log(type(e).__name__, 60))
        raise ExtractError(502, MSG_BUSY.format(ref=ref), ref=ref, billed=True)  # 시간 초과는 이미 요금이 났을 수 있다
    if resp.stop_reason == "max_tokens":
        ref = new_ref()
        log.warning("model_truncated ref=%s model=%s request_id=%s", ref, safe_log(model, 60),
                    safe_log(getattr(resp, "_request_id", None) or "-", 80))
        raise ExtractError(502, f"표가 너무 길어 결과가 잘렸습니다. 사진을 위아래 반으로 나눠 올려 주세요. (오류 번호 {ref})",
                           ref=ref, billed=True)
    for block in resp.content:
        if getattr(block, "type", "") == "tool_use" and block.name == "save_rows":
            inp = block.input or {}
            rows = inp.get("rows")
            if isinstance(rows, list):
                usage = getattr(resp, "usage", None)
                return {
                    "rows": rows,
                    "meta": {k: inp.get(k) for k in ("title", "header_lines", "columns", "footer_rows")},
                    "usage": {"input_tokens": getattr(usage, "input_tokens", 0), "output_tokens": getattr(usage, "output_tokens", 0)},
                    "model": model,
                }
    usage = getattr(resp, "usage", None)
    found = _rows_from_text(resp.content)
    if found is not None:
        rows, meta = found
        log.info("model_text_fallback model=%s rows=%s", safe_log(model, 60), len(rows))
        return {
            "rows": rows,
            "meta": meta,
            "usage": {"input_tokens": getattr(usage, "input_tokens", 0), "output_tokens": getattr(usage, "output_tokens", 0)},
            "model": model,
        }
    ref = new_ref()
    log.warning("model_no_tool_use ref=%s model=%s stop_reason=%s", ref, safe_log(model, 60),
                safe_log(getattr(resp, "stop_reason", "-"), 40))
    raise ExtractError(502, f"표를 읽지 못했습니다. 다시 시도해 주세요. (오류 번호 {ref})", ref=ref, billed=True)


def _rows_from_text(content):
    """도구 대신 글로 답한 경우: 글 안의 JSON({"rows": [...]} 또는 [...])을 찾아 (rows, meta) 로 돌려준다. 못 찾으면 None."""
    text = "".join(getattr(b, "text", "") or "" for b in content or [] if getattr(b, "type", "") == "text")
    if not text.strip():
        return None
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch not in "{[":
            continue
        try:
            obj, _ = dec.raw_decode(text, i)
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("rows"), list):
            return obj["rows"], {k: obj.get(k) for k in ("title", "header_lines", "columns", "footer_rows")}
        if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
            return obj, {}
    return None


def _api_error(e, model: str) -> ExtractError:
    """Anthropic API 오류를 로그에 자세히 남기고, 화면용으로는 범주별 안내 + 오류 번호만 돌려준다."""
    ref = new_ref()
    status = getattr(e, "status_code", 0) or 0
    body = getattr(e, "body", None)
    err = body.get("error") if isinstance(body, dict) and isinstance(body.get("error"), dict) else {}
    etype = err.get("type") or type(e).__name__
    emsg = err.get("message") or ""
    log.warning("anthropic_error ref=%s status=%s type=%s request_id=%s model=%s msg=%s", ref, status,
                safe_log(etype, 60), safe_log(getattr(e, "request_id", None) or "-", 80), safe_log(model, 60),
                safe_log(emsg))
    if status == 429:
        return ExtractError(429, f"요청이 몰려 잠시 처리할 수 없습니다. 1분 뒤 다시 시도해 주세요. (오류 번호 {ref})", ref=ref)
    if status == 413:
        return ExtractError(413, f"사진 용량이 커서 보낼 수 없습니다. 크기를 줄여 다시 올려 주세요. (오류 번호 {ref})", ref=ref)
    if status >= 500:  # 500, 529(과부하) 등 일시적인 문제
        return ExtractError(502, MSG_BUSY.format(ref=ref), ref=ref)
    # 400·401·402·403·404 등: 키, 크레딧, 모델 이름, 요청 형식 같은 서버 쪽 설정 문제. 원인은 로그에서 확인한다.
    return ExtractError(502, MSG_CONFIG.format(ref=ref), ref=ref)


def _precheck_enabled() -> bool:
    return os.environ.get("PRECHECK", "on").strip().lower() not in ("off", "0", "false", "no")


def _small_b64(image_b64: str) -> tuple[str, str]:
    """사전 검사용으로 사진을 줄인다 (이미 prepare_image 를 거친 base64). 반환: (media_type, base64)"""
    img = Image.open(io.BytesIO(base64.b64decode(image_b64))).convert("RGB")
    if max(img.size) > PRECHECK_EDGE:
        scale = PRECHECK_EDGE / max(img.size)
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return "image/jpeg", base64.b64encode(buf.getvalue()).decode("ascii")


_VERDICT_RE = re.compile(r"^\W*(YES|NO)\b", re.IGNORECASE)


def precheck(image_b64: str) -> tuple[bool | None, float]:
    """장부 사진인지 싼 모델로 먼저 확인한다. 반환: (True=장부, False=장부 아님, None=판단 못 함, 든 비용 USD).
    확실히 아니라고 한 경우(False)에만 걸러낸다. 오류·이상한 답은 None 으로 두어 그대로 본 변환을 진행한다(실제 장부가
    잘못 걸러지는 것보다 비용이 조금 더 드는 편이 낫다)."""
    model = os.environ.get("PRECHECK_MODEL", DEFAULT_PRECHECK_MODEL)
    try:
        media, small = _small_b64(image_b64)
        resp = _get_client().with_options(timeout=30.0, max_retries=0).messages.create(
            model=model, max_tokens=10,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media, "data": small}},
                {"type": "text", "text": PRECHECK_PROMPT},
            ]}],
        )
    except Exception as e:  # 사전 검사는 덤이다. 어떤 오류든 본 변환을 막지 않는다 (내용은 로그에만)
        log.warning("precheck_failed model=%s kind=%s detail=%s", safe_log(model, 60), safe_log(type(e).__name__, 60),
                    safe_log(getattr(e, "message", "") or "", 200))
        return None, 0.0
    usage = getattr(resp, "usage", None)
    pin, pout = PRICES.get(model, PRICES[DEFAULT_PRECHECK_MODEL])  # PRICE_IN/OUT 환경변수는 본 모델 가격이므로 쓰지 않는다
    usd = (getattr(usage, "input_tokens", 0) or 0) * pin / 1e6 + (getattr(usage, "output_tokens", 0) or 0) * pout / 1e6
    text = "".join(getattr(b, "text", "") or "" for b in resp.content or [] if getattr(b, "type", "") == "text")
    m = _VERDICT_RE.match(text)
    verdict = None if not m else m.group(1).upper() == "YES"
    log.info("precheck verdict=%s model=%s in=%s out=%s cost=$%.5f", verdict, safe_log(model, 60),
             getattr(usage, "input_tokens", "-"), getattr(usage, "output_tokens", "-"), usd)
    return verdict, usd


MSG_NOT_LEDGER = ("거래처 내역(장부 표) 사진이 아닌 것 같습니다. 장부 표가 보이는 사진으로 바꿔 올려 주세요. "
                  "장부가 맞다면 「그래도 읽기」를 눌러 주세요.")


def count_input_tokens(media_type: str, image_b64: str) -> int:
    """변환 요청과 똑같은 입력의 토큰 수를 센다 (count_tokens, 무료). scripts/cost_check.py 용."""
    resp = _get_client().messages.count_tokens(
        model=os.environ.get("MODEL", DEFAULT_MODEL), tools=[TOOL], tool_choice=TOOL_CHOICE,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
            {"type": "text", "text": PROMPT},
        ]}],
    )
    return resp.input_tokens


def extract_rows(data: bytes, skip_precheck: bool = False) -> dict:
    media, b64 = prepare_image(data)
    pre_usd = 0.0
    if not skip_precheck and _precheck_enabled():
        ok, pre_usd = precheck(b64)
        if ok is False:
            # 값싼 사전 검사만 쓰고 끝낸다. 본 변환(비싼 호출)은 하지 않으므로 하루 한도는 돌려준다.
            raise ExtractError(422, MSG_NOT_LEDGER, billed=False, reason="not_ledger")
    result = call_model(media, b64)
    rows = normalize_rows(result["rows"])
    if not rows:
        # 모델은 이미 호출됐으므로 비용이 난 실패로 센다 (하루 한도 우회 방지)
        raise ExtractError(422, "이미지에서 표의 행을 찾지 못했습니다. 장부 표가 보이는 이미지인지 확인해 주세요.", billed=True)
    return {"rows": rows, "meta": normalize_meta(result.get("meta")), "usage": result.get("usage", {}),
            "model": result.get("model"), "precheck_usd": pre_usd}
