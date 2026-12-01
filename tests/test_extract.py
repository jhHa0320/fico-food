# -*- coding: utf-8 -*-
import base64
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from app import extract


def make_png(w, h):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, format="PNG")
    return buf.getvalue()


def test_prepare_image_downscales_large():
    media, b64 = extract.prepare_image(make_png(5000, 3000))
    img = Image.open(io.BytesIO(base64.b64decode(b64)))
    assert max(img.size) == extract.MAX_LONG_EDGE and media == "image/png"


def test_prepare_image_keeps_small():
    _, b64 = extract.prepare_image(make_png(800, 600))
    assert Image.open(io.BytesIO(base64.b64decode(b64))).size == (800, 600)


def test_prepare_image_rejects_garbage():
    with pytest.raises(extract.ExtractError) as e:
        extract.prepare_image(b"garbage")
    assert e.value.status == 400


def test_normalize_rows_cleans_values():
    rows = extract.normalize_rows([
        {"date": " 2026-01-05 ", "gubun": "", "desc": "가", "qty": "1.00", "price": "1,000", "amount": "1000원",
         "tax": 100.0, "txn": None, "paid": "abc", "balance": float("nan"), "extra": 1},
        "not a dict", None,
    ])
    assert len(rows) == 1
    r = rows[0]
    assert r["date"] == "2026-01-05" and r["gubun"] is None and r["qty"] == 1.0 and r["price"] == 1000.0
    assert r["amount"] == 1000 and r["tax"] == 100 and r["paid"] is None and r["balance"] is None
    assert "extra" not in r and list(r) == extract.ROW_KEYS


class FakeMessages:
    def __init__(self, resp): self.resp = resp; self.kwargs = None
    def create(self, **kw): self.kwargs = kw; return self.resp


def fake_client(resp):
    return SimpleNamespace(messages=FakeMessages(resp))


def tool_resp(rows, stop="tool_use"):
    block = SimpleNamespace(type="tool_use", name="save_rows", input={"rows": rows})
    return SimpleNamespace(content=[block], stop_reason=stop, usage=SimpleNamespace(input_tokens=10, output_tokens=5))


def test_call_model_parses_tool_use(monkeypatch):
    client = fake_client(tool_resp([{"desc": "x"}]))
    monkeypatch.setattr(extract, "_get_client", lambda: client)
    monkeypatch.setenv("MODEL", "model-x")
    out = extract.call_model("image/png", "AAAA")
    assert out["rows"] == [{"desc": "x"}] and out["model"] == "model-x" and out["usage"]["input_tokens"] == 10
    kw = client.messages.kwargs
    # claude-sonnet-5-5 는 도구 강제(tool/any)를 지원하지 않는다 → auto 여야 한다
    assert kw["tool_choice"] == {"type": "auto"}
    assert kw["messages"][0]["content"][0]["source"]["data"] == "AAAA"


def test_call_model_truncated(monkeypatch):
    monkeypatch.setattr(extract, "_get_client", lambda: fake_client(tool_resp([], stop="max_tokens")))
    with pytest.raises(extract.ExtractError) as e:
        extract.call_model("image/png", "AAAA")
    assert "잘렸" in e.value.message


def test_call_model_no_tool_block(monkeypatch):
    resp = SimpleNamespace(content=[SimpleNamespace(type="text", text="hi")], stop_reason="end_turn", usage=None)
    monkeypatch.setattr(extract, "_get_client", lambda: fake_client(resp))
    with pytest.raises(extract.ExtractError):
        extract.call_model("image/png", "AAAA")


def test_tool_schema_has_all_keys():
    props = extract.TOOL["input_schema"]["properties"]["rows"]["items"]["properties"]
    assert list(props) == extract.ROW_KEYS + ["extra"]
    top = extract.TOOL["input_schema"]
    assert set(top["required"]) == {"rows", "title", "header_lines", "columns", "footer_rows", "table_lines"}


def test_prompt_asks_for_layout_as_printed():
    for word in ("title", "header_lines", "columns", "footer_rows", "table_lines", "보이는 그대로"):
        assert word in extract.PROMPT


def test_normalize_meta_cleans_and_aligns():
    m = extract.normalize_meta({
        "title": "  거 래 처 원 장 ",
        "header_lines": ["거래처: 샘플상사", "", None, 123, "x" * 500],
        "columns": [{"label": "일자", "key": "date"}, {"label": "적요", "key": "desc"},
                    {"label": "비고", "key": "bogus"}, {"label": "날짜2", "key": "date"}, "bad"],
        "footer_rows": [["합 계", None, None, 1000, "extra"], [None, None], "bad"],
    })
    assert m["title"] == "거 래 처 원 장"
    assert m["header_lines"][0] == "거래처: 샘플상사" and len(m["header_lines"]) == 2 and len(m["header_lines"][1]) == 300
    assert [c["key"] for c in m["columns"]] == ["date", "desc", None, None]  # 모르는 키·중복 키는 null
    assert m["footer_rows"] == [["합 계", None, None, 1000]]  # 열 개수에 맞추고, 빈 줄은 버림


def test_normalize_meta_handles_garbage():
    assert extract.normalize_meta(None) == {"title": None, "header_lines": [], "columns": [], "footer_rows": [], "table_lines": None}
    assert extract.normalize_meta({"title": 5, "columns": "x", "footer_rows": {"a": 1}})["columns"] == []


def test_normalize_rows_keeps_extra():
    rows = extract.normalize_rows([{"desc": "a", "extra": {" 비고 ": "메모", "": 1, "창고": 3}}, {"desc": "b", "extra": {}}])
    assert rows[0]["extra"] == {"비고": "메모", "창고": 3} and "extra" not in rows[1]


def test_text_inf_nan_are_not_numbers():
    rows = extract.normalize_rows([{"amount": "Infinity", "tax": "nan", "txn": "-inf", "paid": "1,000"}])
    assert rows[0]["amount"] is None and rows[0]["tax"] is None and rows[0]["txn"] is None and rows[0]["paid"] == 1000


def test_meta_drops_blank_columns_with_their_footer_cells():
    m = extract.normalize_meta({
        "columns": [{"label": "일자", "key": "date"}, {"label": "", "key": None}, {"label": "합계", "key": "txn"}],
        "footer_rows": [["합 계", "버릴 칸", 1000]],
    })
    assert [c["label"] for c in m["columns"]] == ["일자", "합계"]
    assert m["footer_rows"] == [["합 계", 1000]]  # 합계 금액이 '합계' 열 아래에 그대로 남는다


def test_client_limits_retries_and_timeout(monkeypatch):
    """재시도마다 비용이 날 수 있으므로 재시도 1번, 시간 제한을 둔다 (가짜 Anthropic 클래스로 인자만 확인)."""
    import anthropic
    seen = {}

    class FakeAnthropic:
        def __init__(self, **kw):
            seen.update(kw)

    monkeypatch.setattr(anthropic, "Anthropic", FakeAnthropic)
    monkeypatch.setattr(extract, "_client", None)
    extract._real_get_client()
    assert seen == {"max_retries": 1, "timeout": 600.0}


def test_table_lines_normalized_against_columns():
    cols = [{"label": "일자", "key": "date"}, {"label": "적요", "key": "desc"}, {"label": "잔액", "key": "balance"}]
    m = extract.normalize_meta({"columns": cols, "table_lines": {
        "vertical_after": ["적요", "없는열", "적요", 5], "row_lines": "transaction", "outer_box": True, "header_shaded": "yes"}})
    assert m["table_lines"] == {"vertical_after": ["적요"], "row_lines": "transaction", "outer_box": True, "header_shaded": None}
    assert extract.normalize_meta({"columns": cols, "table_lines": {"row_lines": "zigzag"}})["table_lines"] is None
    assert extract.normalize_meta({"columns": cols, "table_lines": "grid"})["table_lines"] is None
