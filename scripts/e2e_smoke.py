# -*- coding: utf-8 -*-
"""브라우저로 화면~서버를 끝까지 확인하는 스모크 테스트 (Anthropic 호출은 가짜로 대체).
필요: pip install playwright openpyxl, 크롬. 사용법: CHROME_PATH=/usr/bin/google-chrome python scripts/e2e_smoke.py"""
import json, os, pathlib, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
CODE = "피코푸드-테스트-코드"   # 한글 접속 코드도 동작해야 한다 (헤더는 encodeURIComponent 로 보낸다)
os.environ.update(APP_PASSWORD=CODE, ANTHROPIC_API_KEY="fake", RATE_PER_MIN="50", GLOBAL_RATE_PER_MIN="50",
                  PRECHECK="off")  # 사전 검사는 아래 11) 에서만 켠다 (가짜 판정으로)

import uvicorn
from PIL import Image
from playwright.sync_api import sync_playwright
import openpyxl

from app import extract, main

DEMO = json.loads((ROOT / "tests" / "fixtures" / "demo_detail.json").read_text(encoding="utf-8"))
# 모델이 읽은 값: 소수 셋째 자리 수량(표시 자릿수보다 정밀)과 = 로 시작하는 적요(표 복사 수식 방지 확인용)
ROWS = json.loads(json.dumps(DEMO))
ROWS[0]["qty"], ROWS[0]["price"] = 2.016, 62500       # 2.016 × 62,500 = 126,000 (검산 통과)
ROWS[2]["desc"] = '=HYPERLINK("http://x","샘플")'

FAKE = {"delay": 0.0, "calls": 0, "fail_call": 0}  # fail_call: 이 번째 호출은 오류
# 사진에서 읽은 장부 모양 (가상): 제목, 머리 줄, 인쇄된 열 이름, 아래쪽 합계 줄
LABELS = ["일자", "구분", "계정", "적요", "수량", "단가", "공급가액", "부가세", "합계금액", "결제금액", "잔액"]
KEYS = ["date", "gubun", "account", "desc", "qty", "price", "amount", "tax", "txn", "paid", "balance"]
tot = lambda k: sum(r[k] or 0 for r in DEMO)
META = {
    "title": "거 래 처 원 장 (가상)",
    "header_lines": ["거래처: (가상)샘플상사", "기간: 2026-01-01 ~ 2026-01-31"],
    "columns": [{"label": l, "key": k} for l, k in zip(LABELS, KEYS)],
    "footer_rows": [["합 계", None, None, None, None, None, f"{tot('amount'):,.0f}", tot("tax"), tot("txn"), tot("paid"),
                     DEMO[-1]["balance"]]],
}


def fake_model(media, b64):
    FAKE["calls"] += 1
    if FAKE["delay"]:
        time.sleep(FAKE["delay"])
    if FAKE["fail_call"] and FAKE["calls"] == FAKE["fail_call"]:
        raise extract.ExtractError(502, "Claude 서버가 잠시 바쁩니다. (오류 번호 FAIL01)", ref="FAIL01")
    return {"rows": ROWS, "meta": META, "usage": {"input_tokens": 1, "output_tokens": 1}, "model": "fake"}


extract.call_model = fake_model
# 가짜 모델이 meta 를 주면 서버(extract.normalize_meta)가 정리해서 화면으로 넘긴다

server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=8799, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
for _ in range(50):
    if server.started: break
    time.sleep(0.1)

TMP = pathlib.Path("/tmp/e2e_smoke"); TMP.mkdir(exist_ok=True)
PNGS = []
for i in range(5):
    q = TMP / f"page_{i + 1:02d}.png"; Image.new("RGB", (600, 400), "white").save(q); PNGS.append(str(q))
out = TMP / "result.xlsx"
errors = []
URL = "http://127.0.0.1:8799/"


def add_photos(pg, files, book=0):
    """엑셀 상자(book 번째)의 「사진 추가」에 파일을 넣는다."""
    pg.locator(".book").nth(book).locator("input.bfile").set_input_files(files)


def start(pg, names=None):
    """「변환 시작」을 누르고, 엑셀 이름 창이 뜨면 (names 가 있으면 채워서) 확인을 누른다."""
    pg.click("#go")
    if pg.locator("#namedlg").is_visible():
        for i, n in enumerate(names or []):
            pg.locator("#dlgfields input").nth(i).fill(n)
        pg.click("#dlgok")
        assert pg.locator("#namedlg").is_hidden()


def new_page(b, **kw):
    pg = b.new_page(viewport={"width": 1400, "height": 900}, accept_downloads=True,
                    permissions=["clipboard-read", "clipboard-write"], **kw)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "502" not in m.text and "422" not in m.text else None)
    pg.on("dialog", lambda d: d.accept())  # 「처음부터 다시」 확인 창
    return pg


try:
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("CHROME_PATH", "/usr/bin/google-chrome"), args=["--no-sandbox"])
        pg = new_page(b)
        pg.goto(URL)
        assert pg.locator("#inputView").is_visible() and pg.locator("#resultView").is_hidden()  # 처음엔 입력 화면만
        assert pg.locator("#stop").is_disabled()  # 중지는 결과 화면에서, 변환 중에만 누를 수 있다
        assert pg.locator(".bdrop").is_visible() and pg.locator(".bdrop").bounding_box()["height"] >= 300  # 큰 사진 넣는 칸
        # 0) 접속 코드 저장 버튼: 틀리면 안내, 맞으면 접힘
        pg.fill("#code", "wrong"); pg.click("#codesave")
        pg.wait_for_selector("#codemsg.err", timeout=5000)
        assert "맞지 않습니다" in pg.inner_text("#codemsg") and pg.locator("#codefield").is_visible()
        assert pg.evaluate("localStorage.getItem('ledger_code')") is None   # 틀린 코드는 저장하지 않는다
        pg.fill("#code", CODE); pg.press("#code", "Enter")
        pg.wait_for_selector("#codebar:not([hidden])", timeout=5000)
        assert not pg.locator("#codefield").is_visible()
        assert pg.evaluate("localStorage.getItem('ledger_code')") == CODE   # 한글 코드, 서버 확인 뒤에만 저장
        print("접속 코드 저장 확인:", pg.inner_text("#codestate"))
        pg.click("#codechange")
        # 1) 틀린 코드
        pg.fill("#code", "wrong"); add_photos(pg, PNGS[0])
        # 변환 시작 → 엑셀 이름 창: 취소하면 시작하지 않고, 이름을 넣고 확인하면 그 이름이 쓰인다
        pg.click("#go"); assert pg.locator("#namedlg").is_visible()
        assert pg.evaluate("document.activeElement === document.querySelector('#dlgfields input')")
        pg.click("#dlgcancel"); assert pg.locator("#namedlg").is_hidden() and pg.locator("#inputView").is_visible()
        start(pg, ["첫 장부"])
        pg.wait_for_selector(".files .chip.err", timeout=10000)
        assert pg.locator("#inputView").is_visible() and not pg.locator("#result").is_visible()  # 코드가 틀리면 입력 화면으로 돌아온다
        assert "접속 코드가 맞지 않습니다" in pg.inner_text("#istatus")
        print("틀린 코드 안내:", pg.inner_text(".files .item").replace("\n", " "))
        # 2) 맞는 코드
        assert pg.locator(".bhead input").input_value() == "첫 장부"
        assert pg.evaluate("localStorage.getItem('ledger_code')") is None   # 틀린 코드를 지웠고, 입력만 한 코드는 저장 안 함
        pg.fill("#code", CODE); start(pg)
        assert pg.evaluate("localStorage.getItem('ledger_code')") is None   # 「저장」 없이 변환하면 기억하지 않는다
        assert pg.locator("#namedlg").is_hidden()  # 한 번 정한 엑셀은 다시 묻지 않는다
        assert pg.locator("#resultView").is_visible() and pg.locator("#inputView").is_hidden()  # 결과 화면으로 넘어감
        pg.wait_for_selector("#tbl tbody tr.data", timeout=15000)
        print("검산:", pg.inner_text("#vtext"))
        assert pg.locator("#plist").is_hidden()  # 모두 끝나면 사진별 진행 칩은 숨긴다
        assert pg.locator("#tbl tbody tr.data").count() == len(DEMO)
        assert pg.locator("#rempty").is_hidden()
        assert META["title"] in pg.inner_text("#ledgerhead") and "거래처: (가상)샘플상사" in pg.inner_text("#ledgerhead")
        heads = [t.strip() for t in pg.locator("#tbl thead th").all_inner_texts()]
        assert heads[1:12] == LABELS, heads   # 사진에 인쇄된 열 이름·순서
        assert pg.locator("#tbl tr.footrow").count() == 1 and "합 계" in pg.inner_text("#tbl tr.footrow")
        # 2-1) 바꾸지 않은 칸에서 Enter → 값이 그대로 (반올림해서 몰래 바꾸지 않기)
        q0 = pg.locator("#tbl tbody tr.data").nth(0).locator("input").nth(4)   # 수량 칸
        assert q0.input_value() == "2.016", q0.input_value()
        q0.focus(); q0.press("Enter"); q0.press("Tab")
        assert q0.input_value() == "2.016" and pg.locator("#verdict.ok").is_visible()
        # 2-2) 표 복사: = 로 시작하는 글자는 ' 를 붙여 수식이 되지 않게, 숫자(음수 포함)는 그대로
        pg.click("#copy")
        clip = pg.evaluate("navigator.clipboard.readText()")
        assert "\t'=HYPERLINK(" in clip and "\t=HYPERLINK(" not in clip, clip[:300]
        assert "\t-79500\t" in clip and "'-" not in clip, clip
        # 3) 수정 -> 검산 반응
        inp = pg.locator("#tbl tbody tr.data").nth(1).locator("input").nth(6)  # 금액 칸
        assert pg.locator("#verdict.ok").is_visible()
        inp.fill("1"); inp.press("Tab")
        assert pg.locator("#tbl tbody tr.data.bad").count() >= 1
        assert pg.locator("#verdict.bad").is_visible() and pg.locator("#nextbad").is_visible()
        pg.click("#nextbad")
        assert pg.evaluate("document.activeElement.classList.contains('cell-bad')")
        inp.fill(str(DEMO[1]["amount"])); inp.press("Tab")
        assert pg.locator("#tbl tbody tr.data.bad").count() == 0
        assert pg.locator("#verdict.ok").is_visible()
        # 4) 원본 보기 창
        pg.locator("#tbl tbody tr.data").nth(3).locator("td.act button", has_text="원본").click()
        assert pg.locator("#modal").is_visible()
        pg.keyboard.press("Escape"); assert pg.locator("#modal").is_hidden()
        # 5) 엑셀 이름 바꾸고 저장
        pg.fill("#fnameinput", "e2e 장부")  # 결과 화면 저장 막대에서 바로 이름 바꾸기
        with pg.expect_download() as dl:
            pg.click("#save")
        assert dl.value.suggested_filename == "e2e 장부.xlsx", dl.value.suggested_filename
        dl.value.save_as(out)
        # 6) + 로 추가, − 로 빼기 (입력 화면으로 돌아가서)
        pg.go_back(); assert pg.locator("#inputView").is_visible()  # 브라우저 뒤로 가기
        add_photos(pg, PNGS[1])
        assert pg.locator(".files .item").count() == 2
        pg.locator(".files .item").nth(1).locator("button.minus").click()
        assert pg.locator(".files .item").count() == 1
        # 7) 처음부터 다시 → 모두 지워지고 입력 화면
        pg.click("#toresult"); pg.click("#reset")
        assert pg.locator(".files .item").count() == 0 and pg.locator("#inputView").is_visible() and pg.locator("#result").is_hidden()
        assert pg.locator("#toresult").is_hidden()
        # 8) 엑셀 파일 수를 2로 → 상자 2개, 첫 상자 3장 + 둘째 상자 1장
        assert pg.locator(".book").count() == 1 and pg.inner_text("#bookcount") == "1"
        pg.click("#bookplus")
        assert pg.locator(".book").count() == 2 and pg.inner_text("#bookcount") == "2"
        add_photos(pg, PNGS[:3], 0)
        add_photos(pg, PNGS[3:4], 1)
        bsize = lambda i: pg.locator(".book").nth(i).locator(".bsize").inner_text()
        assert (bsize(0), bsize(1)) == ("3장", "1장"), (bsize(0), bsize(1))
        # 첫 상자 맨 아래 사진의 ↓ → 둘째 상자로 옮겨지고, ↑ 로 되돌아온다
        pg.locator(".book").nth(0).locator(".item").nth(2).locator("button", has_text="↓").click()
        assert (bsize(0), bsize(1)) == ("2장", "2장")
        pg.locator(".book").nth(1).locator(".item").nth(0).locator("button", has_text="↑").click()
        assert (bsize(0), bsize(1)) == ("3장", "1장")
        # 엑셀 수 3 → 2 (빈 상자는 확인 없이 빠짐)
        pg.click("#bookplus"); assert pg.locator(".book").count() == 3
        pg.click("#bookminus"); assert pg.locator(".book").count() == 2
        pg.locator(".bhead input").nth(1).fill("둘째 장부")
        start(pg)
        for _ in range(200):
            if pg.locator(".files .chip.done").count() == 4: break
            time.sleep(0.1)
        assert pg.locator(".files .chip.done").count() == 4
        assert pg.locator("#tabs button").count() == 2
        assert pg.locator("#tbl tbody tr.data").count() == 3 * len(DEMO)
        pg.locator("#tabs button").nth(1).click()
        assert pg.locator("#tbl tbody tr.data").count() == len(DEMO)
        downloads = []
        pg.on("download", lambda d: downloads.append(d))
        pg.click("#saveall")
        for _ in range(100):
            if len(downloads) == 2: break
            time.sleep(0.1)
        names = sorted(d.suggested_filename for d in downloads)
        assert names == ["둘째 장부.xlsx", "장부1.xlsx"], names
        for d in downloads:
            path = TMP / d.suggested_filename; d.save_as(path)
            ws = openpyxl.load_workbook(path).active
            n = 3 if d.suggested_filename == "장부1.xlsx" else 1
            want = (len(DEMO) + 1) * n        # 사진마다 데이터 줄 + 합계 줄 1개
            assert ws.max_row == 5 + want, (d.suggested_filename, ws.max_row, want)
            assert ws["A1"].value == META["title"]   # 엑셀 안 제목은 사진의 제목 (파일 이름이 아님)
        print("엑셀 나누기 확인:", names)
        # 9) 중지
        pg.click("#reset")
        FAKE["delay"] = 2.0
        add_photos(pg, PNGS[:2]); start(pg)
        pg.wait_for_selector("#plist .chip.work", timeout=5000)
        assert pg.locator("#stop").is_enabled()
        pg.click("#stop")
        pg.wait_for_selector("#status:has-text('중지했습니다')", timeout=5000)
        assert pg.locator(".files .chip.done").count() == 0 and pg.locator("#go").is_enabled()
        print("중지 확인:", pg.inner_text("#status"))
        FAKE["delay"] = 0.0
        # 9-2) 사진을 모두 읽어야 엑셀 저장이 켜진다
        pg.click("#reset")                                           # 결과 화면의 「처음부터 다시」
        FAKE["calls"], FAKE["fail_call"] = 0, 2   # 두 장 중 둘째 장만 오류
        add_photos(pg, PNGS[:2]); start(pg)
        pg.wait_for_selector("#status:has-text('끝났')", timeout=10000)
        assert pg.locator("#tbl tbody tr.data").count() > 0          # 첫 장 결과는 보인다
        assert pg.locator("#save").is_disabled() and pg.locator("#savehint").is_visible()
        assert "1장" in pg.inner_text("#savehint")
        print("저장 잠김 확인:", pg.inner_text("#savehint"))
        FAKE["fail_call"] = 0
        pg.click("#back"); start(pg)                                 # 오류 난 사진만 다시 읽기
        pg.wait_for_selector("#status:has-text('끝났')", timeout=10000)
        assert pg.locator("#save").is_enabled() and pg.locator("#savehint").is_hidden()
        # 10) 서버 오류가 2번 연달아 나면 나머지 사진은 보내지 않고 멈춘다
        calls = []
        def failing(media, b64):
            calls.append(1)
            raise extract.ExtractError(502, "서버 설정 문제로 변환하지 못했습니다. 관리자에게 오류 번호 ABC123를 알려 주세요.", ref="ABC123")
        extract.call_model = failing
        pg2 = new_page(b)
        pg2.goto(URL)
        pg2.fill("#code", CODE); add_photos(pg2, PNGS[:3]); start(pg2)
        pg2.wait_for_selector("#status:has-text('멈췄')", timeout=15000)
        assert len(calls) == 2, calls
        assert "ABC123" in pg2.inner_text("#plist")
        print("연속 오류 멈춤 확인:", pg2.inner_text("#status"))
        # 11) 사전 검사가 장부가 아니라고 하면 변환하지 않고, 「그래도 읽기」로 검사 없이 읽을 수 있다
        extract.call_model = fake_model
        os.environ["PRECHECK"] = "on"
        verdicts = []
        extract.precheck = lambda b64: (verdicts.append(1), (False, 0.0))[1]
        FAKE["calls"], FAKE["fail_call"] = 0, 0
        pg3 = new_page(b)
        pg3.goto(URL)
        pg3.fill("#code", CODE); add_photos(pg3, PNGS[:2]); start(pg3)
        pg3.wait_for_selector("#status:has-text('읽은 사진이 없')", timeout=15000)
        assert FAKE["calls"] == 0 and len(verdicts) == 2        # 비싼 호출은 한 번도 없었다
        assert pg3.locator("#plist .msg.err:has-text('장부')").count() == 2
        assert pg3.locator("#plist button.force").count() == 2
        pg3.locator("#plist button.force").first.click()
        pg3.wait_for_selector("#status:has-text('끝났')", timeout=15000)
        assert FAKE["calls"] == 1                                   # 누른 사진은 검사 없이 읽었다
        # 안 누른 사진은 같이 다시 시도되지만 검사에서 또 걸러진다
        assert pg3.locator("#plist .chip.done").count() == 1 and pg3.locator("#plist button.force").count() == 1
        print("사전 검사 확인: 걸러짐 → 그래도 읽기")
        os.environ["PRECHECK"] = "off"
        b.close()
finally:
    server.should_exit = True
ws = openpyxl.load_workbook(out).active
# 저장한 엑셀이 사진 모양 그대로인지: 제목 → 머리 줄 → 빈 줄 → 인쇄된 열 이름 → 데이터 → 합계 줄
vals = lambda r: [c.value for c in ws[r]]
assert ws["A1"].value == META["title"], ws["A1"].value          # 사용자가 정한 이름("e2e 장부")은 엑셀 안에 없다
assert all(c.value != "e2e 장부" for row in ws.iter_rows() for c in row)
assert ws["A2"].value == META["header_lines"][0] and ws["A3"].value == META["header_lines"][1] and ws["A4"].value is None
assert vals(5) == LABELS, vals(5)
assert ws["D6"].value == DEMO[0]["desc"] and ws["G6"].value == DEMO[0]["amount"]
assert ws["E6"].value == 2.016 and ws["F6"].value == 62500   # Enter 를 눌러도 읽은 정밀도 그대로
assert ws["D8"].value == ROWS[2]["desc"] and ws["D8"].data_type == "s"   # 엑셀 파일 안에서는 글자 (수식 아님)
foot = 6 + len(DEMO)
assert ws.cell(foot, 1).value == "합 계" and ws.cell(foot, 7).value == tot("amount"), vals(foot)   # "1,234" → 숫자
assert ws.max_row == foot and ws.freeze_panes == "A6"
assert all(c.value != "검산" for row in ws.iter_rows() for c in row)   # 엑셀에는 검산 칸을 넣지 않는다
assert not errors, errors
print("E2E OK: 줄", len(DEMO), "엑셀 저장·나누기·중지·처음부터 다시 확인")
