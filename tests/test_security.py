# -*- coding: utf-8 -*-
import io

import pytest
from PIL import Image

from app import extract, main


def post(client, data, code="secret-code", ctype="image/png", headers=None):
    h = {"X-Access-Code": code}
    h.update(headers or {})
    return client.post("/api/transcribe", files={"file": ("a.png", data, ctype)}, headers=h)


def test_security_headers_on_page_and_api(client, png_bytes, fake_model):
    for r in (client.get("/"), post(client, png_bytes)):
        assert "script-src 'self'" in r.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"


def test_page_has_no_inline_script(client):
    html = client.get("/").text
    assert "<script>" not in html  # CSP 가 inline script 를 막으므로 모든 스크립트는 파일로


def test_no_api_docs_exposed(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_access_checked_before_size(client, fake_model):
    # 틀린 코드면 파일 크기와 상관없이 401 (본문을 처리하기 전에 거부)
    assert post(client, b"x" * 100, code="bad", headers={}).status_code == 401
    assert fake_model == []


def test_declared_body_too_large_rejected(client, fake_model):
    big = b"x" * (extract.MAX_UPLOAD_BYTES + main.FORM_OVERHEAD + 10)
    assert post(client, big).status_code == 413
    assert fake_model == []


def test_missing_file_field(client, fake_model):
    r = client.post("/api/transcribe", data={"x": "1"}, headers={"X-Access-Code": "secret-code"})
    assert r.status_code == 400 and fake_model == []


def test_too_many_files_rejected(client, png_bytes, fake_model):
    r = client.post("/api/transcribe", headers={"X-Access-Code": "secret-code"},
                    files=[("file", ("a.png", png_bytes, "image/png")), ("file", ("b.png", png_bytes, "image/png"))])
    assert r.status_code == 400 and fake_model == []


def test_global_fail_lock_even_with_changing_ip(client, png_bytes, fake_model, monkeypatch):
    """X-Forwarded-For 를 바꿔 IP 를 위조해도 전체 실패 한도에서 막힌다."""
    ips = iter(f"10.0.0.{i}" for i in range(1000))
    monkeypatch.setattr(main, "_client_ip", lambda req: next(ips))
    for _ in range(main.GLOBAL_FAIL_LIMIT):
        assert post(client, png_bytes, code="bad").status_code == 401
    assert post(client, png_bytes, code="bad").status_code == 429
    assert fake_model == []


def test_global_rate_limit_even_with_changing_ip(client, png_bytes, fake_model, monkeypatch):
    monkeypatch.setenv("GLOBAL_RATE_PER_MIN", "3")
    ips = iter(f"10.0.1.{i}" for i in range(1000))
    monkeypatch.setattr(main, "_client_ip", lambda req: next(ips))
    assert [post(client, png_bytes).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert len(fake_model) == 3


def test_huge_resolution_image_rejected(client, fake_model):
    buf = io.BytesIO()
    Image.new("1", (8000, 6000)).save(buf, format="PNG")  # 4,800만 화소, 파일은 작음
    assert len(buf.getvalue()) < extract.MAX_UPLOAD_BYTES
    r = post(client, buf.getvalue())
    assert r.status_code == 413 and fake_model == []


def test_wrong_real_format_rejected(client, fake_model):
    buf = io.BytesIO()
    Image.new("RGB", (50, 50)).save(buf, format="GIF")
    r = post(client, buf.getvalue(), ctype="image/png")  # 이름표만 PNG
    assert r.status_code == 400 and fake_model == []


def test_error_detail_does_not_leak_internals(client, png_bytes, monkeypatch):
    def boom(*a):
        raise RuntimeError("secret internal path /srv/app")
    monkeypatch.setattr(extract, "call_model", boom)
    from fastapi.testclient import TestClient
    r = TestClient(main.app, raise_server_exceptions=False).post(
        "/api/transcribe", files={"file": ("a.png", png_bytes, "image/png")}, headers={"X-Access-Code": "secret-code"})
    assert r.status_code == 500 and "secret" not in r.text


def test_unexpected_error_gives_ref_only(png_bytes, monkeypatch, caplog):
    def boom(*a):
        raise RuntimeError("secret internal path /srv/app")
    monkeypatch.setattr(extract, "call_model", boom)
    from fastapi.testclient import TestClient
    with caplog.at_level("INFO", logger="ledger"):
        r = TestClient(main.app, raise_server_exceptions=False).post(
            "/api/transcribe", files={"file": ("a.png", png_bytes, "image/png")}, headers={"X-Access-Code": "secret-code"})
    assert r.status_code == 500 and "오류 번호" in r.json()["detail"] and "secret" not in r.text
    ref = r.json()["detail"].split("오류 번호 ")[1][:6]
    assert ref in caplog.text and "RuntimeError" in caplog.text  # 원인은 로그에


def test_failed_unbilled_call_refunds_quota(client, png_bytes, monkeypatch):
    monkeypatch.setenv("DAILY_LIMIT", "1")
    def boom(*a):
        raise extract.ExtractError(502, "x", ref="ABC123")
    monkeypatch.setattr(extract, "call_model", boom)
    assert post(client, png_bytes).status_code == 502
    assert post(client, png_bytes).status_code == 502  # 한도 1인데도 다시 시도 가능 (비용 없는 실패는 돌려줌)


def test_billed_failure_counts_quota(client, png_bytes, monkeypatch):
    monkeypatch.setenv("DAILY_LIMIT", "1")
    def boom(*a):
        raise extract.ExtractError(502, "x", ref="ABC123", billed=True)
    monkeypatch.setattr(extract, "call_model", boom)
    assert post(client, png_bytes).status_code == 502
    assert post(client, png_bytes).status_code == 429


def test_access_code_never_logged(client, png_bytes, fake_model, caplog):
    with caplog.at_level("INFO", logger="ledger"):
        post(client, png_bytes, code="wrong-code-XYZ")
        post(client, png_bytes)
    assert "wrong-code-XYZ" not in caplog.text and "secret-code" not in caplog.text
    assert "test-key" not in caplog.text
