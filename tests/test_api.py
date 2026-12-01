# -*- coding: utf-8 -*-


def post(client, png, code="secret-code", ctype="image/png", name="a.png", data=None):
    return client.post("/api/transcribe", files={"file": (name, data if data is not None else png, ctype)},
                       headers={"X-Access-Code": code})


def test_healthz(client):
    assert client.get("/healthz").json() == {"ok": True}


def test_static_page_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "장부 엑셀 변환" in r.text


def test_success_normalizes_numbers(client, png_bytes, fake_model):
    r = post(client, png_bytes)
    assert r.status_code == 200
    body = r.json()
    row = body["rows"][0]
    assert row["qty"] == 2.0 and row["price"] == 63000.0 and row["amount"] == 126000
    assert row["paid"] is None
    assert set(body) == {"rows", "meta"}  # 모델 이름·토큰 수는 화면에 보내지 않는다
    assert r.headers["cache-control"] == "no-store"
    assert len(fake_model) == 1
    assert body["meta"] == {"title": None, "header_lines": [], "columns": [], "footer_rows": [], "table_lines": None}  # 모델이 안 주면 빈 값


def test_wrong_code_401_and_model_not_called(client, png_bytes, fake_model):
    assert post(client, png_bytes, code="nope").status_code == 401
    assert post(client, png_bytes, code="").status_code == 401
    assert fake_model == []


def test_fails_closed_without_password(client, png_bytes, fake_model, monkeypatch):
    monkeypatch.delenv("APP_PASSWORD")
    assert post(client, png_bytes).status_code == 503
    assert fake_model == []


def test_fails_closed_without_api_key(client, png_bytes, fake_model, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert post(client, png_bytes).status_code == 503


def test_bruteforce_lockout(client, png_bytes, fake_model):
    for _ in range(8):
        assert post(client, png_bytes, code="bad").status_code == 401
    assert post(client, png_bytes, code="bad").status_code == 429  # 틀린 코드는 잠시 막힘
    assert fake_model == []
    # 같은 IP 로 보이는 사용자(프록시 뒤 등)가 막히지 않도록 맞는 코드는 통과
    assert post(client, png_bytes, code="secret-code").status_code == 200


def test_rate_limit_per_minute(client, png_bytes, fake_model, monkeypatch):
    monkeypatch.setenv("RATE_PER_MIN", "2")
    assert post(client, png_bytes).status_code == 200
    assert post(client, png_bytes).status_code == 200
    assert post(client, png_bytes).status_code == 429
    assert len(fake_model) == 2


def test_daily_limit(client, png_bytes, fake_model, monkeypatch):
    monkeypatch.setenv("DAILY_LIMIT", "1")
    monkeypatch.setenv("RATE_PER_MIN", "100")
    assert post(client, png_bytes).status_code == 200
    r = post(client, png_bytes)
    assert r.status_code == 429 and "오늘 사용 한도" in r.json()["detail"]


def test_rejects_non_image_type(client, png_bytes, fake_model):
    assert post(client, png_bytes, ctype="text/plain", name="a.txt").status_code == 400
    assert fake_model == []


def test_rejects_corrupt_image(client, fake_model):
    r = post(client, None, data=b"not an image at all")
    assert r.status_code == 400 and fake_model == []


def test_rejects_too_large(client, fake_model, monkeypatch):
    from app import extract
    monkeypatch.setattr(extract, "MAX_UPLOAD_BYTES", 1000)
    r = post(client, None, data=b"x" * 2000)
    assert r.status_code == 413 and fake_model == []


def test_model_error_is_reported(client, png_bytes, monkeypatch):
    from app import extract

    def boom(*a):
        raise extract.ExtractError(502, "Claude 처리 중 오류가 났습니다.")

    monkeypatch.setattr(extract, "call_model", boom)
    r = post(client, png_bytes)
    assert r.status_code == 502 and "오류" in r.json()["detail"]


def test_empty_rows_is_422(client, png_bytes, monkeypatch):
    from app import extract
    monkeypatch.setattr(extract, "call_model", lambda m, b: {"rows": [], "usage": {}, "model": "x"})
    assert post(client, png_bytes).status_code == 422


def test_default_daily_limit_is_20(client, png_bytes, fake_model, monkeypatch):
    monkeypatch.setenv("RATE_PER_MIN", "100")
    monkeypatch.setenv("GLOBAL_RATE_PER_MIN", "100")
    codes = [post(client, png_bytes).status_code for _ in range(21)]
    assert codes[:20] == [200] * 20 and codes[20] == 429
    assert len(fake_model) == 20


def test_cost_is_logged(client, png_bytes, fake_model, caplog):
    import logging
    with caplog.at_level(logging.INFO, logger="ledger"):
        post(client, png_bytes)
    # 가짜 사용량 입력 1,600 / 출력 200, 가격 $2/$10 → $0.0052
    assert "cost=$0.0052" in caplog.text and "today=1/20" in caplog.text


def check(client, code):
    return client.post("/api/check-code", headers={"X-Access-Code": code})


def test_check_code_ok_and_wrong(client, fake_model):
    assert check(client, "secret-code").json() == {"ok": True}
    assert check(client, "nope").status_code == 401
    assert fake_model == []  # 모델 호출(비용) 없음


def test_check_code_shares_lockout(client, png_bytes, fake_model):
    for _ in range(8):
        assert check(client, "bad").status_code == 401
    assert check(client, "bad").status_code == 429       # 잠금은 코드 확인과 변환이 함께 쓴다
    assert post(client, png_bytes, code="bad").status_code == 429
    assert check(client, "secret-code").status_code == 200  # 맞는 코드는 통과


def test_check_code_fails_closed(client, monkeypatch):
    monkeypatch.delenv("APP_PASSWORD")
    assert check(client, "anything").status_code == 503
