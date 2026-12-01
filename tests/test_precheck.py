# -*- coding: utf-8 -*-
"""사전 검사: 장부 사진인지 싼 모델로 먼저 확인해 아니면 비싼 변환을 건너뛴다. 네트워크는 쓰지 않는다."""
import json

import anthropic
import httpx2 as httpx
import pytest

from app import extract
from tests.test_sdk_contract import ROWS, message_json

HAIKU_ALIASES = ("claude-haiku-5-5",)


def verdict_json(text, in_tok=1500, out_tok=2):
    return {
        "id": "msg_pre", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "stop_sequence": None,
        "usage": {"input_tokens": in_tok, "output_tokens": out_tok},
    }


def transport(monkeypatch, pre_text="YES", pre_status=200):
    """모델 이름으로 사전 검사 호출과 본 변환 호출을 구분해 답하는 가짜 전송. 호출 기록을 돌려준다."""
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        if body["model"] in HAIKU_ALIASES:
            if pre_status != 200:
                return httpx.Response(pre_status, json={"type": "error", "error": {"type": "api_error", "message": "boom sk-ant-api03-SECRETSECRET"}})
            return httpx.Response(200, json=verdict_json(pre_text))
        return httpx.Response(200, json=message_json())

    client = anthropic.Anthropic(api_key="test-key", max_retries=0,
                                 http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(extract, "_get_client", lambda: client)
    monkeypatch.setenv("PRECHECK", "on")
    return seen


def models(seen):
    return [b["model"] for b in seen]


def test_ledger_goes_on_to_full_read(monkeypatch, png_bytes):
    seen = transport(monkeypatch, "YES")
    out = extract.extract_rows(png_bytes)
    assert models(seen) == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert out["rows"][0]["amount"] == ROWS[0]["amount"]
    # 1500 토큰 * $0.10/M + 2 토큰 * $0.50/M
    assert out["precheck_usd"] == pytest.approx(1500 * 0.10 / 1e6 + 2 * 0.50 / 1e6)


def test_not_ledger_skips_expensive_call(monkeypatch, png_bytes):
    seen = transport(monkeypatch, "NO")
    with pytest.raises(extract.ExtractError) as e:
        extract.extract_rows(png_bytes)
    assert models(seen) == ["claude-haiku-5-5"]  # 비싼 모델은 부르지 않았다
    assert e.value.status == 422 and e.value.reason == "not_ledger"
    assert e.value.billed is False  # 하루 한도는 돌려준다
    assert "그래도 읽기" in e.value.message


def test_precheck_request_is_small_and_cheap(monkeypatch, png_bytes):
    seen = transport(monkeypatch, "YES")
    extract.extract_rows(png_bytes)
    pre = seen[0]
    assert pre["max_tokens"] <= 20 and "tools" not in pre
    img = pre["messages"][0]["content"][0]["source"]
    assert img["media_type"] == "image/jpeg"


def test_precheck_image_is_downscaled():
    import base64, io
    from PIL import Image
    big = Image.new("RGB", (3000, 2000), "white")
    buf = io.BytesIO(); big.save(buf, format="PNG")
    media, small = extract._small_b64(base64.b64encode(buf.getvalue()).decode())
    img = Image.open(io.BytesIO(base64.b64decode(small)))
    assert media == "image/jpeg" and max(img.size) == extract.PRECHECK_EDGE


@pytest.mark.parametrize("text", ["YES", "yes", "Yes.", " YES\n", "YES, 장부입니다"])
def test_yes_variants(monkeypatch, png_bytes, text):
    seen = transport(monkeypatch, text)
    extract.extract_rows(png_bytes)
    assert len(seen) == 2


@pytest.mark.parametrize("text", ["NO", "no", "No.", "NO - 사람 사진"])
def test_no_variants(monkeypatch, png_bytes, text):
    seen = transport(monkeypatch, text)
    with pytest.raises(extract.ExtractError):
        extract.extract_rows(png_bytes)
    assert len(seen) == 1


@pytest.mark.parametrize("text", ["", "잘 모르겠습니다", "NOT SURE", "NONE"])
def test_unclear_answer_fails_open(monkeypatch, png_bytes, text):
    """모호한 답은 거르지 않고 본 변환을 한다 (실제 장부가 잘못 걸러지는 것을 막는다)."""
    seen = transport(monkeypatch, text)
    out = extract.extract_rows(png_bytes)
    assert models(seen) == ["claude-haiku-5-5", "claude-sonnet-5-5"] and out["rows"]


def test_precheck_api_error_fails_open_and_is_logged_safely(monkeypatch, png_bytes, caplog):
    seen = transport(monkeypatch, pre_status=500)
    with caplog.at_level("INFO", logger="ledger"):
        out = extract.extract_rows(png_bytes)
    assert out["rows"] and models(seen)[-1] == "claude-sonnet-5-5"
    assert "precheck_failed" in caplog.text
    assert "SECRETSECRET" not in caplog.text and "sk-ant-api03" not in caplog.text


def test_skip_precheck_goes_straight_to_full_read(monkeypatch, png_bytes):
    seen = transport(monkeypatch, "NO")
    out = extract.extract_rows(png_bytes, skip_precheck=True)
    assert models(seen) == ["claude-sonnet-5-5"] and out["rows"] and out["precheck_usd"] == 0.0


def test_precheck_off_by_env(monkeypatch, png_bytes):
    seen = transport(monkeypatch, "NO")
    monkeypatch.setenv("PRECHECK", "off")
    out = extract.extract_rows(png_bytes)
    assert models(seen) == ["claude-sonnet-5-5"] and out["rows"]


def test_precheck_model_env(monkeypatch, png_bytes):
    seen = transport(monkeypatch, "YES")
    monkeypatch.setenv("PRECHECK_MODEL", "my-cheap-model")
    extract.extract_rows(png_bytes)
    assert models(seen)[0] == "my-cheap-model"


# ---- 서버(API) 쪽 ----
def post(client, png_bytes, headers=None):
    h = {"X-Access-Code": "secret-code"}
    h.update(headers or {})
    return client.post("/api/transcribe", files={"file": ("a.png", png_bytes, "image/png")}, headers=h)


def test_api_not_ledger_is_422_with_reason_and_refunds(client, png_bytes, monkeypatch):
    from app import main
    seen = transport(monkeypatch, "NO")
    monkeypatch.setenv("DAILY_LIMIT", "1")
    for _ in range(3):  # 한도가 1이어도 걸러진 사진은 사용량을 쓰지 않으므로 계속 올릴 수 있다
        r = post(client, png_bytes)
        assert r.status_code == 422 and r.headers["X-Reason"] == "not_ledger"
        assert "장부" in r.json()["detail"]
    assert main._daily["count"] == 0
    assert set(models(seen)) == {"claude-haiku-5-5"}


def test_api_skip_header_reads_anyway(client, png_bytes, monkeypatch):
    seen = transport(monkeypatch, "NO")
    r = post(client, png_bytes, {"X-Skip-Check": "1"})
    assert r.status_code == 200 and r.json()["rows"]
    assert models(seen) == ["claude-sonnet-5-5"]


def test_api_ok_logs_precheck_cost(client, png_bytes, monkeypatch, caplog):
    transport(monkeypatch, "YES")
    with caplog.at_level("INFO", logger="ledger"):
        r = post(client, png_bytes)
    assert r.status_code == 200
    assert "precheck=$0.00015" in caplog.text
    assert set(r.json()) == {"rows", "meta"}  # 응답에는 여전히 rows, meta 만


def test_api_wrong_code_never_reaches_precheck(client, png_bytes, monkeypatch):
    seen = transport(monkeypatch, "YES")
    r = post(client, png_bytes, {"X-Access-Code": "nope"})
    assert r.status_code == 401 and seen == []
