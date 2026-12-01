# -*- coding: utf-8 -*-
"""브라우저로 화면~서버를 끝까지 확인하는 스모크 테스트 (Anthropic 호출은 가짜로 대체).
필요: pip install playwright openpyxl, 크롬. 사용법: CHROME_PATH=/usr/bin/google-chrome python scripts/e2e_smoke.py"""
import io, json, os, pathlib, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(APP_PASSWORD="e2e-code", ANTHROPIC_API_KEY="fake", RATE_PER_MIN="50")

import uvicorn
from PIL import Image
from playwright.sync_api import sync_playwright
import openpyxl

from app import extract, main

DEMO = json.loads((ROOT / "static" / "demo_detail.json").read_text(encoding="utf-8"))
extract.call_model = lambda media, b64: {"rows": DEMO, "usage": {"input_tokens": 1, "output_tokens": 1}, "model": "fake"}

server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=8799, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
for _ in range(50):
    if server.started: break
    time.sleep(0.1)

png = ROOT / "e2e_page.png"
Image.new("RGB", (600, 400), "white").save(png)
out = pathlib.Path("/tmp/e2e_result.xlsx")
errors = []
try:
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("CHROME_PATH", "/usr/bin/google-chrome"), args=["--no-sandbox"])
        pg = b.new_page(viewport={"width": 1200, "height": 900}, accept_downloads=True)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "502" not in m.text else None)  # CSP 위반 등
        pg.goto("http://127.0.0.1:8799/")
        # 1) 틀린 코드
        pg.fill("#code", "wrong"); pg.set_input_files("#file", str(png)); pg.click("#go")
        pg.wait_for_selector(".files .chip.err", timeout=10000)
        assert not pg.locator("#result").is_visible()  # 변환 전에는 결과 영역이 숨겨져 있다
        print("틀린 코드 안내:", pg.inner_text(".files li").replace("\n", " "))
        # 2) 맞는 코드
        pg.fill("#code", "e2e-code"); pg.click("#go")
        pg.wait_for_selector("#tbl tbody tr", timeout=15000)
        print("타일:", pg.inner_text("#tiles").replace("\n", " | "))
        assert pg.locator("#tbl tbody tr").count() == len(DEMO)
        # 3) 수정 -> 검산 반응
        inp = pg.locator("#tbl tbody tr").nth(1).locator("input").nth(6)  # 금액 칸
        assert pg.locator("#verdict.ok").is_visible()
        inp.fill("1"); inp.press("Tab")
        assert pg.locator("#tbl tbody tr.bad").count() >= 1
        assert pg.locator("#verdict.bad").is_visible() and pg.locator("#nextbad").is_visible()
        pg.click("#nextbad")
        assert pg.evaluate("document.activeElement.classList.contains('cell-bad')")
        inp.fill(str(DEMO[1]["amount"])); inp.press("Tab")
        assert pg.locator("#tbl tbody tr.bad").count() == 0
        assert pg.locator("#verdict.ok").is_visible()
        # 4) 저장
        pg.fill("#title", "e2e 장부")
        with pg.expect_download() as dl:
            pg.click("#save")
        dl.value.save_as(out)
        # 5) 서버 오류가 2번 연달아 나면 나머지 사진은 보내지 않고 멈춘다
        calls = []
        def failing(media, b64):
            calls.append(1)
            raise extract.ExtractError(502, "서버 설정 문제로 변환하지 못했습니다. 관리자에게 오류 번호 ABC123를 알려 주세요.", ref="ABC123")
        extract.call_model = failing
        pg2 = b.new_page(); pg2.on("pageerror", lambda e: errors.append(str(e)))
        pg2.goto("http://127.0.0.1:8799/")
        pngs = []
        for i in range(3):
            q = ROOT / f"e2e_fail_{i}.png"; Image.new("RGB", (300, 200), "white").save(q); pngs.append(str(q))
        try:
            pg2.fill("#code", "e2e-code"); pg2.set_input_files("#file", pngs); pg2.click("#go")
            pg2.wait_for_selector("#status:has-text('멈췄')", timeout=15000)
            assert len(calls) == 2, calls
            assert "ABC123" in pg2.inner_text("#files")
            print("연속 오류 멈춤 확인:", pg2.inner_text("#status"))
        finally:
            for q in pngs: pathlib.Path(q).unlink(missing_ok=True)
        b.close()
finally:
    server.should_exit = True
    png.unlink(missing_ok=True)
ws = openpyxl.load_workbook(out).active
assert ws["A1"].value == "e2e 장부" and ws.max_row == 4 + len(DEMO), (ws["A1"].value, ws.max_row)
assert not errors, errors
print("E2E OK: 줄", len(DEMO), "엑셀 저장 확인")
