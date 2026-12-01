# -*- coding: utf-8 -*-
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import extract, main

extract._real_get_client = extract._get_client  # no_real_api 가 바꾸기 전 원래 함수 (인자 확인 테스트용)


@pytest.fixture(autouse=True)
def no_real_api(monkeypatch):
    """어떤 테스트도 실제 Anthropic API 를 부르지 못하게 막는다. 필요한 테스트는 가짜 클라이언트로 덮어쓴다."""
    def forbidden():
        raise AssertionError("테스트에서 실제 Anthropic 클라이언트를 만들려고 했습니다. call_model 또는 _get_client 를 가짜로 바꾸세요.")
    monkeypatch.setattr(extract, "_get_client", forbidden)
    monkeypatch.setattr(extract, "_client", None)


@pytest.fixture(autouse=True)
def fast_lock(monkeypatch):
    monkeypatch.setattr(main, "LOCKED_DELAY", 0)  # 잠금 중 지연은 테스트에서 끈다


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret-code")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("DAILY_LIMIT", raising=False)
    monkeypatch.delenv("RATE_PER_MIN", raising=False)
    monkeypatch.setenv("PRECHECK", "off")  # 사전 검사는 전용 테스트(test_precheck.py)에서만 켠다
    main.reset_limits()
    yield
    main.reset_limits()


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def fake_model(monkeypatch):
    """Anthropic 호출을 가짜로 바꾼다. 호출 횟수를 calls 에 기록."""
    calls = []

    def fake(media_type, image_b64):
        calls.append((media_type, len(image_b64)))
        return {
            "rows": [
                {"date": "2026-01-05", "gubun": "출고", "account": "매출", "desc": "샘플", "qty": "2.00",
                 "price": "63,000", "amount": 126000, "tax": 12600, "txn": 138600, "paid": None, "balance": 138600},
            ],
            "usage": {"input_tokens": 1600, "output_tokens": 200},
            "model": "fake-model",
        }

    monkeypatch.setattr(extract, "call_model", fake)
    return calls
