# -*- coding: utf-8 -*-
"""실제 anthropic SDK 를 그대로 쓰되 HTTP 전송만 가짜로 바꾼 테스트.
- 우리가 보내는 요청이 SDK 를 통과해 실제 API 형식(JSON)으로 나가는지
- 실제 API 형식의 응답을 SDK 가 파싱한 결과를 우리가 제대로 읽는지
- API 오류(401/429/529/크레딧 부족, 연결 실패)가 한국어 안내로 바뀌는지
네트워크는 전혀 쓰지 않는다."""
import json

import anthropic
import httpx2 as httpx  # anthropic SDK 2.x 가 쓰는 HTTP 라이브러리
import pytest

from app import extract

ROWS = [{"date": "2026-01-05", "gubun": "출고", "account": "매출", "desc": "샘플", "qty": 2, "price": 63000,
         "amount": 126000, "tax": 12600, "txn": 138600, "paid": None, "balance": 138600}]


def message_json(rows=ROWS, stop_reason="tool_use"):
    """Messages API 가 실제로 돌려주는 모양의 응답."""
    return {
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5",
        "content": [{"type": "tool_use", "id": "toolu_test", "name": "save_rows", "input": {"rows": rows}}],
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1750, "output_tokens": 2100},
    }


def use_transport(monkeypatch, handler):
    seen = []

    def wrapped(request: httpx.Request):
        seen.append(request)
        return handler(request)

    client = anthropic.Anthropic(api_key="test-key", max_retries=0,
                                 http_client=httpx.Client(transport=httpx.MockTransport(wrapped)))
    monkeypatch.setattr(extract, "_get_client", lambda: client)
    return seen


def test_request_shape_and_response_parsing(monkeypatch):
    seen = use_transport(monkeypatch, lambda r: httpx.Response(200, json=message_json()))
    monkeypatch.setenv("MODEL", "claude-sonnet-5-5")
    out = extract.call_model("image/png", "QUJD")
    assert out["rows"] == ROWS
    assert out["usage"] == {"input_tokens": 1750, "output_tokens": 2100}

    req = seen[0]
    assert req.url.path == "/v1/messages" and "test-key" in (req.headers.get("x-api-key", "") + req.headers.get("authorization", ""))
    body = json.loads(req.content)
    assert body["model"] == "claude-sonnet-5-5"
    assert body["tool_choice"] == {"type": "auto"}  # tool/any 는 Sonnet 5.5 에서 400
    assert body["tools"][0]["name"] == "save_rows"
    img = body["messages"][0]["content"][0]
    assert img == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}


def test_full_extract_rows_through_sdk(monkeypatch, png_bytes):
    use_transport(monkeypatch, lambda r: httpx.Response(200, json=message_json()))
    out = extract.extract_rows(png_bytes)
    assert out["rows"][0]["amount"] == 126000 and out["rows"][0]["paid"] is None


def test_truncated_response(monkeypatch):
    use_transport(monkeypatch, lambda r: httpx.Response(200, json=message_json(stop_reason="max_tokens")))
    with pytest.raises(extract.ExtractError) as e:
        extract.call_model("image/png", "QUJD")
    assert "잘렸" in e.value.message


def err(status, etype, msg, request_id="req_test123"):
    return lambda r: httpx.Response(status, headers={"request-id": request_id},
                                    json={"type": "error", "error": {"type": etype, "message": msg}})


CONFIG = "서버 설정 문제"
BUSY = "잠시 바쁘거나"


@pytest.mark.parametrize("handler,status,phrase,secret", [
    (err(401, "authentication_error", "invalid x-api-key"), 502, CONFIG, "x-api-key"),
    (err(403, "permission_error", "key not allowed for model"), 502, CONFIG, "not allowed"),
    (err(404, "not_found_error", "model: claude-sonnet-5-5"), 502, CONFIG, "claude-sonnet"),
    (err(400, "invalid_request_error", "Your credit balance is too low to access the Anthropic API."), 502, CONFIG, "credit"),
    (err(400, "invalid_request_error", "tool_choice: bad value"), 502, CONFIG, "tool_choice"),
    (err(429, "rate_limit_error", "rate limited"), 429, "몰려", "rate limited"),
    (err(529, "overloaded_error", "Overloaded"), 502, BUSY, "Overloaded"),
    (err(500, "api_error", "Internal server error"), 502, BUSY, "Internal"),
])
def test_api_errors_screen_vs_log(monkeypatch, caplog, handler, status, phrase, secret):
    """화면 문구에는 범주별 안내와 오류 번호만, 원인은 로그에만."""
    use_transport(monkeypatch, handler)
    with caplog.at_level("WARNING", logger="ledger"):
        with pytest.raises(extract.ExtractError) as e:
            extract.call_model("image/png", "QUJD")
    x = e.value
    assert x.status == status and phrase in x.message
    assert x.ref and f"오류 번호 {x.ref}" in x.message
    assert secret not in x.message and "error" not in x.message.lower()
    assert x.billed is False
    line = next(r.getMessage() for r in caplog.records if x.ref in r.getMessage())
    assert secret in line and "request_id=req_test123" in line and "status=" in line


def test_log_is_sanitized(monkeypatch, caplog):
    nasty = "bad sk-ant-api03-SECRETSECRETSECRET\nFAKE log line " + "x" * 1000
    use_transport(monkeypatch, err(400, "invalid_request_error", nasty))
    with caplog.at_level("WARNING", logger="ledger"):
        with pytest.raises(extract.ExtractError):
            extract.call_model("image/png", "QUJD")
    text = caplog.text
    assert "SECRETSECRET" not in text and "sk-ant-api0***" in text
    assert "\nFAKE" not in text  # 줄바꿈으로 가짜 로그 줄을 만들 수 없다
    assert max(len(r.getMessage()) for r in caplog.records) < 700


def test_refs_are_random():
    assert len({extract.new_ref() for _ in range(50)}) == 50


def test_connection_error(monkeypatch):
    def boom(r):
        raise httpx.ConnectError("no route", request=r)
    use_transport(monkeypatch, boom)
    with pytest.raises(extract.ExtractError) as e:
        extract.call_model("image/png", "QUJD")
    assert e.value.status == 502 and BUSY in e.value.message and e.value.ref


def test_guard_blocks_real_client():
    """자동 적용되는 no_real_api 가 실제 클라이언트 생성을 막는지 확인."""
    with pytest.raises(AssertionError):
        extract._get_client()


def text_message(text):
    m = message_json()
    m["content"] = [{"type": "text", "text": text}]
    m["stop_reason"] = "end_turn"
    return m


def test_text_json_fallback(monkeypatch):
    """모델이 도구 대신 글로 JSON 을 답해도 읽는다."""
    text = "다음과 같습니다.\n```json\n" + json.dumps({"rows": ROWS}, ensure_ascii=False) + "\n```"
    use_transport(monkeypatch, lambda r: httpx.Response(200, json=text_message(text)))
    out = extract.call_model("image/png", "QUJD")
    assert out["rows"] == ROWS


def test_text_without_json_is_error(monkeypatch):
    use_transport(monkeypatch, lambda r: httpx.Response(200, json=text_message("표를 찾지 못했습니다.")))
    with pytest.raises(extract.ExtractError) as e:
        extract.call_model("image/png", "QUJD")
    assert e.value.billed and e.value.ref and "오류 번호" in e.value.message


def test_sonnet_rejects_forced_tool_choice_is_not_sent(monkeypatch):
    """실제로 났던 오류: tool_choice type tool/any 를 보내면 400. 우리 요청에는 들어 있지 않아야 한다."""
    def handler(r):
        body = json.loads(r.content)
        if body.get("tool_choice", {}).get("type") in ("tool", "any"):
            return httpx.Response(400, json={"type": "error", "error": {"type": "invalid_request_error",
                "message": 'tool_choice: type "tool" and "any" are not supported for this model.'}})
        return httpx.Response(200, json=message_json())
    use_transport(monkeypatch, handler)
    assert extract.call_model("image/png", "QUJD")["rows"] == ROWS


META = {"title": "거 래 처 원 장", "header_lines": ["거래처: (가상)샘플상사", "기간: 2026-01-01 ~ 2026-01-31"],
        "columns": [{"label": "일자", "key": "date"}, {"label": "적요", "key": "desc"}, {"label": "합계금액", "key": "txn"}],
        "footer_rows": [["합 계", None, 138600]],
        "table_lines": {"vertical_after": ["적요"], "row_lines": "transaction", "outer_box": True, "header_shaded": False}}


def test_layout_meta_round_trip(monkeypatch, png_bytes):
    m = message_json()
    m["content"][0]["input"].update(META)
    use_transport(monkeypatch, lambda r: httpx.Response(200, json=m))
    out = extract.extract_rows(png_bytes)
    assert out["meta"] == META and out["rows"][0]["txn"] == 138600


def test_text_fallback_keeps_meta(monkeypatch):
    text = json.dumps(dict(META, rows=ROWS), ensure_ascii=False)
    use_transport(monkeypatch, lambda r: httpx.Response(200, json=text_message(text)))
    assert extract.call_model("image/png", "QUJD")["meta"]["title"] == "거 래 처 원 장"
