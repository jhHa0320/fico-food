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
    assert list(props) == extract.ROW_KEYS
