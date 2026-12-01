# -*- coding: utf-8 -*-
"""장부 이미지 -> 행(JSON) 변환. Anthropic API 호출은 이 파일에만 모아 둔다."""
import base64
import io
import os

from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_TYPES = {"image/png", "image/jpeg", "image/webp"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_LONG_EDGE = 2576          # 이보다 크면 줄여서 보낸다 (큰 이미지는 어차피 API에서 줄어든다)
MAX_BASE64_BYTES = 4_500_000  # API 이미지 5MB 제한 여유
MAX_PIXELS = 40_000_000       # 이보다 해상도가 크면 거부 (작은 파일로 메모리를 터뜨리는 이미지 방지)
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_DAILY_LIMIT = 20
# 100만 토큰당 달러 (입력, 출력). 로그에 비용을 찍는 용도. PRICE_IN, PRICE_OUT 환경변수로 바꿀 수 있다.
# 최신 가격: https://docs.claude.com/en/docs/about-claude/pricing
PRICES = {"claude-sonnet-5-5": (2.0, 10.0)}
ROW_KEYS = ["date", "gubun", "account", "desc", "qty", "price", "amount", "tax", "txn", "paid", "balance"]
NUM_KEYS = {"qty", "price", "amount", "tax", "txn", "paid", "balance"}


class ExtractError(Exception):
    """사용자에게 보여줄 수 있는 오류. status 는 HTTP 상태 코드."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


PROMPT = "\n".join([
    "첨부한 이미지는 인쇄된 한국어 장부(거래 원장)의 한 쪽입니다. 표의 모든 행을 위에서 아래로 빠짐없이 옮겨 적고 save_rows 도구로 제출하세요.",
    "각 행의 키: date (날짜 YYYY-MM-DD 또는 null), gubun (구분: 출고/입금/반입 등 또는 null), account (계정과목 또는 null),",
    "desc (적요), qty (수량), price (단가), amount (금액), tax (세액), txn (거래금액), paid (결제액), balance (잔액).",
    "규칙:",
    "1) 숫자는 쉼표 없는 숫자로 쓰고 음수는 음수로 씁니다. 비어 있는 칸과 표에 없는 열(예: 수량·단가·금액·세액이 없는 요약 장부)은 null입니다.",
    "2) 한 거래가 여러 줄이면 첫 줄에만 date, gubun, account, txn(또는 paid), balance가 있습니다. 이어지는 줄은 그 값들을 null로 둡니다.",
    "3) 쪽이 시작될 때 날짜 없이 이어지는 줄이 있으면 그대로 날짜 null로 옮깁니다.",
    "4) desc는 이미지에 보이는 글자를 한 글자씩 그대로 옮기고 추측하거나 고치지 마세요. 두 줄로 나뉜 적요는 한 줄로 이어 붙입니다.",
    "5) 장부 제목, 보고 기간, 쪽 번호, 맨 아래 합계 표는 제외하고 거래 행만 옮깁니다.",
])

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
                    },
                    "required": ROW_KEYS,
                },
            }
        },
        "required": ["rows"],
    },
}


def prepare_image(data: bytes) -> tuple[str, str]:
    """업로드된 이미지를 검증하고 (media_type, base64) 로 돌려준다. 너무 크면 줄인다."""
    try:
        img = Image.open(io.BytesIO(data))  # 여기서는 머리 정보만 읽는다
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ExtractError(400, "이미지를 읽을 수 없습니다. PNG 또는 JPG 파일인지 확인해 주세요.")
    if img.format not in ("PNG", "JPEG", "WEBP"):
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
        return float(str(v).replace(",", "").replace("원", "").strip())
    except ValueError:
        return None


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
        out.append(row)
    return out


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
        _client = anthropic.Anthropic()  # ANTHROPIC_API_KEY 환경변수를 읽는다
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
            tool_choice={"type": "tool", "name": "save_rows"},
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
                {"type": "text", "text": PROMPT},
            ]}],
        )
    except anthropic.AuthenticationError:
        raise ExtractError(500, "서버의 API 키 설정에 문제가 있습니다. 관리자에게 알려 주세요.")
    except anthropic.RateLimitError:
        raise ExtractError(429, "요청이 몰려 잠시 처리할 수 없습니다. 1분 뒤 다시 시도해 주세요.")
    except anthropic.APIConnectionError:
        raise ExtractError(502, "Claude 서버에 연결하지 못했습니다. 잠시 뒤 다시 시도해 주세요.")
    except anthropic.APIStatusError as e:
        if getattr(e, "status_code", 0) == 402 or "credit" in str(e).lower():
            raise ExtractError(502, "API 크레딧이 부족합니다. 관리자에게 알려 주세요.")
        raise ExtractError(502, "Claude 처리 중 오류가 났습니다. 잠시 뒤 다시 시도해 주세요.")
    if resp.stop_reason == "max_tokens":
        raise ExtractError(502, "표가 너무 길어 결과가 잘렸습니다. 이미지를 반으로 나눠 올려 주세요.")
    for block in resp.content:
        if getattr(block, "type", "") == "tool_use" and block.name == "save_rows":
            rows = (block.input or {}).get("rows")
            if isinstance(rows, list):
                usage = getattr(resp, "usage", None)
                return {
                    "rows": rows,
                    "usage": {"input_tokens": getattr(usage, "input_tokens", 0), "output_tokens": getattr(usage, "output_tokens", 0)},
                    "model": model,
                }
    raise ExtractError(502, "표를 읽지 못했습니다. 다시 시도해 주세요.")


def extract_rows(data: bytes) -> dict:
    media, b64 = prepare_image(data)
    result = call_model(media, b64)
    rows = normalize_rows(result["rows"])
    if not rows:
        raise ExtractError(422, "이미지에서 표의 행을 찾지 못했습니다. 장부 표가 보이는 이미지인지 확인해 주세요.")
    return {"rows": rows, "usage": result.get("usage", {}), "model": result.get("model")}
