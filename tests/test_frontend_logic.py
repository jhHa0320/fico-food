# -*- coding: utf-8 -*-
"""static/verify.js 와 static/xlsx.js 를 node 로 돌려 검산·엑셀 생성이 맞는지 확인한다 (node 필요)."""
import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
FIXTURES = ROOT / "tests" / "fixtures"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node 가 없습니다")


def run_node(script: str) -> str:
    return subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, cwd=ROOT).stdout


VERIFY = f"const {{verifyRows}} = require('{STATIC / 'verify.js'}'); const fs=require('fs');"


@pytest.mark.parametrize("name", ["demo_detail.json", "demo_summary.json"])
def test_demo_data_passes_all_checks(name):
    out = run_node(VERIFY + f"const rows=JSON.parse(fs.readFileSync('{FIXTURES / name}','utf8'));"
                   "const r=verifyRows(rows); console.log(JSON.stringify({f:r.flagged,t:r.total}));")
    res = json.loads(out)
    assert res["f"] == 0 and res["t"] > 5


def test_amount_change_is_flagged():
    out = run_node(VERIFY + f"const rows=JSON.parse(fs.readFileSync('{FIXTURES / 'demo_detail.json'}','utf8'));"
                   "rows[4].amount += 1000; const r=verifyRows(rows);"
                   "console.log(JSON.stringify(r.issues.map((x,i)=>x.length?i:-1).filter(i=>i>=0)));")
    flagged = json.loads(out)
    assert 4 in flagged and len(flagged) >= 2  # 그 줄 + 거래 첫 줄(합계 불일치)


def test_balance_change_is_flagged_once():
    out = run_node(VERIFY + f"const rows=JSON.parse(fs.readFileSync('{FIXTURES / 'demo_summary.json'}','utf8'));"
                   "rows[5].balance += 10; const r=verifyRows(rows);"
                   "console.log(JSON.stringify(r.issues.map((x,i)=>x.length?i:-1).filter(i=>i>=0)));")
    assert json.loads(out) == [5]


def test_xlsx_default_columns_without_spec(tmp_path):
    """열 지정이 없으면(예전 응답·예시 데이터) 기본 열 이름으로 1행부터 쓴다."""
    openpyxl = pytest.importorskip("openpyxl")
    out = tmp_path / "t.xlsx"
    run_node(f"const {{buildXlsx}} = require('{STATIC / 'xlsx.js'}'); const fs=require('fs');"
             f"const rows=JSON.parse(fs.readFileSync('{FIXTURES / 'demo_detail.json'}','utf8'));"
             f"fs.writeFileSync('{out}', buildXlsx(rows,{{}}));")
    ws = openpyxl.load_workbook(out).active
    rows = json.loads((FIXTURES / "demo_detail.json").read_text(encoding="utf-8"))
    assert [c.value for c in ws[1]][:4] == ["날짜", "구분", "계정과목", "적요"] and ws.freeze_panes == "A2"
    assert ws.cell(2, 4).value == rows[0]["desc"] and ws.cell(2, 7).value == rows[0]["amount"]
    assert ws.max_row == 1 + len(rows)


def test_xlsx_drops_empty_optional_columns(tmp_path):
    ws = build(tmp_path, [{"date": "2026-01-05", "desc": "가", "txn": 1, "paid": None, "balance": 1}], {}).active
    assert [c.value for c in ws[1]] == ["날짜", "구분", "계정과목", "적요", "거래금액", "결제액", "잔액"]


def test_xlsx_keeps_precision(tmp_path):
    ws = build(tmp_path, [{"date": "2026-01-05", "qty": 1.125, "price": 1234.56, "amount": 1389}], {}).active
    hdr = [c.value for c in ws[1]]
    assert ws.cell(2, hdr.index("수량") + 1).value == 1.125 and ws.cell(2, hdr.index("단가") + 1).value == 1234.56


def build(tmp_path, rows, opts):
    """buildXlsx 를 node 로 돌려 openpyxl 로 연다."""
    openpyxl = pytest.importorskip("openpyxl")
    out = tmp_path / "x.xlsx"
    src = tmp_path / "in.json"
    src.write_text(json.dumps({"rows": rows, "opts": opts}, ensure_ascii=False), encoding="utf-8")
    run_node(f"const {{buildXlsx}} = require('{STATIC / 'xlsx.js'}'); const fs=require('fs');"
             f"const d=JSON.parse(fs.readFileSync('{src}','utf8'));"
             f"fs.writeFileSync('{out}', buildXlsx(d.rows, d.opts));")
    return openpyxl.load_workbook(out)


SPEC = [{"label": "일자", "key": "date"}, {"label": "적요", "key": "desc"}, {"label": "비고", "key": None},
        {"label": "공급가액", "key": "amount"}, {"label": "잔액", "key": "balance"}]


def test_xlsx_mirrors_ledger_layout(tmp_path):
    rows = [
        {"date": "2026-01-05", "desc": "가", "amount": 1000, "balance": 1100, "extra": {"비고": "현금"}},
        {"date": None, "desc": "나", "amount": 2000, "balance": None},
        {"_raw": ["합 계", None, None, "3,000", 1100]},
    ]
    wb = build(tmp_path, rows, {"title": "거 래 처 원 장", "headerLines": ["거래처: 가상상사", "기간: 2026-01"], "columnSpec": SPEC})
    ws = wb.active
    assert ws["A1"].value == "거 래 처 원 장" and "A1:E1" in [str(m) for m in ws.merged_cells.ranges]
    assert ws["A2"].value == "거래처: 가상상사" and ws["A3"].value == "기간: 2026-01" and ws["A4"].value is None
    assert [c.value for c in ws[5]] == ["일자", "적요", "비고", "공급가액", "잔액"]   # 인쇄된 열 이름·순서 그대로
    assert ws["A6"].value.strftime("%Y-%m-%d") == "2026-01-05" and ws["C6"].value == "현금" and ws["D6"].value == 1000
    assert ws["B7"].value == "나" and ws["E7"].value is None
    assert ws["A8"].value == "합 계" and ws["D8"].value == 3000 and ws["E8"].value == 1100   # "3,000" → 숫자
    assert ws.freeze_panes == "A6"   # 열 이름 바로 아래에서 고정
    assert all("검산" != c.value for row in ws.iter_rows() for c in row)


def test_xlsx_without_title_starts_with_header_lines(tmp_path):
    ws = build(tmp_path, [{"date": "2026-01-05", "desc": "가"}], {"headerLines": ["거래처: 가"], "columnSpec": SPEC[:2]}).active
    assert ws["A1"].value == "거래처: 가" and [c.value for c in ws[3]] == ["일자", "적요"] and ws.freeze_panes == "A4"


def test_xlsx_never_writes_note_column(tmp_path):
    ws = build(tmp_path, [{"date": "2026-01-05", "desc": "가", "txn": 1, "note": "틀림"}], {"title": "t"}).active
    assert ws["A1"].value == "t" and "검산" not in [c.value for c in ws[3]] and ws.freeze_panes == "A4"
    assert all(c.value != "틀림" for row in ws.iter_rows() for c in row)


def test_xlsx_borders_follow_table_lines(tmp_path):
    """사진의 선 모양대로: 거래가 바뀔 때만 가로선, 지정한 열 왼쪽에만 세로선, 바깥 테두리, 음영 없는 열 이름 줄."""
    openpyxl = pytest.importorskip("openpyxl")
    out = tmp_path / "lines.xlsx"
    spec = [{"key": k, "label": k} for k in ("date", "gubun", "desc", "amount", "balance")]
    rows = [{"date": "2026-01-05", "gubun": "출고", "desc": "가", "amount": 1, "balance": 1},
            {"desc": "나", "amount": 2},
            {"date": "2026-01-06", "gubun": "입금", "desc": "다", "balance": 3}]
    run_node(f"const {{buildXlsx}} = require('{STATIC / 'xlsx.js'}'); const fs=require('fs');"
             f"fs.writeFileSync('{out}', buildXlsx({json.dumps(rows, ensure_ascii=False)},"
             f"{{columnSpec:{json.dumps(spec)}, lines:{{vertical:[2], rows:'transaction', outer:true, headerShaded:false}}}}));")
    ws = openpyxl.load_workbook(out).active
    b = lambda ref: ws[ref].border
    has = lambda side: side is not None and side.style == "thin"
    # 1행 = 열 이름(위아래 선, 음영 없음)
    assert has(b("A1").top) and has(b("A1").bottom) and ws["A1"].fill.fgColor.rgb in (None, "00000000")
    # 세로선: A 왼쪽(바깥), C 왼쪽(지정), E 오른쪽(바깥). B 왼쪽은 없음
    assert has(b("A2").left) and has(b("C2").left) and has(b("E2").right) and not has(b("B2").left)
    # 가로선: 같은 거래의 둘째 줄(3행)은 위 선 없음, 새 거래(4행)는 위 선 있음, 마지막 줄은 아래 선(바깥)
    assert not has(b("C3").top) and has(b("C4").top) and has(b("C4").bottom)
    # 값이 없는 칸도 테두리를 그린다
    assert ws["E3"].value is None and has(b("E3").right)


def test_xlsx_grid_when_no_lines(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    out = tmp_path / "grid.xlsx"
    run_node(f"const {{buildXlsx}} = require('{STATIC / 'xlsx.js'}'); const fs=require('fs');"
             f"fs.writeFileSync('{out}', buildXlsx([{{desc:'가', amount:1}},{{desc:'나'}}], {{}}));")
    ws = openpyxl.load_workbook(out).active
    # 격자: 모든 칸에 왼쪽·위 선, 마지막 열에 오른쪽 선, 마지막 줄에 아래 선 (선은 한 번씩만 그린다)
    last_col = ws.max_column
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
        for c in row:
            assert c.border.left.style == "thin" and c.border.top.style == "thin", c.coordinate
            if c.column == last_col:
                assert c.border.right.style == "thin"
            if c.row == ws.max_row:
                assert c.border.bottom.style == "thin"
