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
