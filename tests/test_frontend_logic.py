# -*- coding: utf-8 -*-
"""static/verify.js 와 static/xlsx.js 를 node 로 돌려 검산·엑셀 생성이 맞는지 확인한다 (node 필요)."""
import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node 가 없습니다")


def run_node(script: str) -> str:
    return subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, cwd=ROOT).stdout


VERIFY = f"const {{verifyRows}} = require('{STATIC / 'verify.js'}'); const fs=require('fs');"


@pytest.mark.parametrize("name", ["demo_detail.json", "demo_summary.json"])
def test_demo_data_passes_all_checks(name):
    out = run_node(VERIFY + f"const rows=JSON.parse(fs.readFileSync('{STATIC / name}','utf8'));"
                   "const r=verifyRows(rows); console.log(JSON.stringify({f:r.flagged,t:r.total}));")
    res = json.loads(out)
    assert res["f"] == 0 and res["t"] > 5


def test_amount_change_is_flagged():
    out = run_node(VERIFY + f"const rows=JSON.parse(fs.readFileSync('{STATIC / 'demo_detail.json'}','utf8'));"
                   "rows[4].amount += 1000; const r=verifyRows(rows);"
                   "console.log(JSON.stringify(r.issues.map((x,i)=>x.length?i:-1).filter(i=>i>=0)));")
    flagged = json.loads(out)
    assert 4 in flagged and len(flagged) >= 2  # 그 줄 + 거래 첫 줄(합계 불일치)


def test_balance_change_is_flagged_once():
    out = run_node(VERIFY + f"const rows=JSON.parse(fs.readFileSync('{STATIC / 'demo_summary.json'}','utf8'));"
                   "rows[5].balance += 10; const r=verifyRows(rows);"
                   "console.log(JSON.stringify(r.issues.map((x,i)=>x.length?i:-1).filter(i=>i>=0)));")
    assert json.loads(out) == [5]


def test_xlsx_roundtrip(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    out = tmp_path / "t.xlsx"
    run_node(f"const {{buildXlsx}} = require('{STATIC / 'xlsx.js'}'); const fs=require('fs');"
             f"const rows=JSON.parse(fs.readFileSync('{STATIC / 'demo_detail.json'}','utf8'));"
             f"fs.writeFileSync('{out}', buildXlsx(rows,{{title:'테스트 장부'}}));")
    ws = openpyxl.load_workbook(out).active
    rows = json.loads((STATIC / "demo_detail.json").read_text(encoding="utf-8"))
    assert ws["A1"].value == "테스트 장부" and ws["A4"].value == "날짜"
    assert ws.cell(5, 4).value == rows[0]["desc"] and ws.cell(5, 7).value == rows[0]["amount"]
    assert ws.max_row == 4 + len(rows)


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
    assert "검산" not in [c.value for c in ws[4]] and ws.freeze_panes == "A5"
