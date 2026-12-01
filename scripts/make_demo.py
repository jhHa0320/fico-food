# -*- coding: utf-8 -*-
"""가상의 샘플 장부(실제 거래 데이터 아님)를 만들어 tests/fixtures/demo_*.json 으로 저장한다.
모든 값은 검산이 통과하도록 계산해서 만든다. 사용법: python scripts/make_demo.py"""
import json, pathlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "tests" / "fixtures"
KEYS = ["date", "gubun", "account", "desc", "qty", "price", "amount", "tax", "txn", "paid", "balance"]


def row(**kw):
    return {k: kw.get(k) for k in KEYS}


def detail():
    """품목 상세형: 수량·단가·금액·세액이 있는 장부"""
    items = {
        "A": ("샘플용기 A형/뚜껑/300입", 63000),
        "B": ("샘플용기 A형/몸체/300입", 79500),
        "C": ("샘플소스 3g*250입*8", 107000),
        "D": ("샘플초장 40g 150입", 20600),
        "E": ("샘플생강 80g*48입", 63000),
        "F": ("샘플포장지 100*12", 43000),
        "G": ("샘플장갑/니트릴/M/100입", 7500),
    }
    # (날짜, [(품목, 수량)...]) / ("pay", 날짜, 금액) / ("ret", 날짜, 품목, 수량)
    script = [
        ("sale", "2026-01-05", [("A", 2), ("B", 2), ("D", 5)]),
        ("sale", "2026-01-12", [("C", 1), ("E", 1), ("G", 3)]),
        ("pay", "2026-01-15", 400000),
        ("sale", "2026-01-20", [("F", 3), ("D", 10)]),
        ("ret", "2026-01-22", "B", 1),
        ("sale", "2026-01-28", [("A", 1), ("B", 1), ("C", 2), ("E", 2)]),
        ("pay", "2026-02-03", 600000),
        ("sale", "2026-02-09", [("D", 6), ("G", 4)]),
    ]
    rows, bal = [], 1000000  # 시작 잔액(가상)
    for s in script:
        if s[0] == "sale":
            first, ssum, tsum, grp = True, 0, 0, []
            for code, q in s[2]:
                name, price = items[code]
                amt, tax = q * price, q * price // 10
                ssum += amt; tsum += tax
                grp.append(row(desc=name, qty=float(q), price=float(price), amount=amt, tax=tax))
            bal += ssum + tsum
            grp[0].update(date=s[1], gubun="출고", account="매출", txn=ssum + tsum, balance=bal)
            rows += grp
        elif s[0] == "pay":
            bal -= s[2]
            rows.append(row(date=s[1], gubun="입금", account="외상매출", desc="샘플상회 외상매출", paid=s[2], balance=bal))
        else:
            name, price = items[s[2]]
            q = s[3]
            amt, tax = -q * price, -(q * price // 10)
            bal += amt + tax
            rows.append(row(date=s[1], gubun="반입", account="매출", desc=name, qty=float(-q), price=float(-price),
                            amount=amt, tax=tax, txn=amt + tax, balance=bal))
    return rows


def summary():
    """요약형: 거래 한 건이 한 줄이고 거래금액·결제액·잔액만 있는 장부"""
    script = [
        ("o", "2026-03-01", "샘플용기 B형/뚜껑/600입외 3건", 391490),
        ("o", "2026-03-02", "샘플용기 C형/400입외 12건", 1789700),
        ("o", "2026-03-03", "샘플양념 2.5k*4입", 495000),
        ("p", "2026-03-13", "샘플상회 외상매출", 1976060),
        ("o", "2026-03-16", "샘플계란 1k*8팩외 10건", 1646700),
        ("o", "2026-03-18", "샘플새우/6LH(20미*20팩", 1103260),
        ("r", "2026-03-20", "샘플용기 B형/뚜껑/600입", -177100),
        ("o", "2026-03-23", "샘플새우 10g(20미*25팩)외 17건", 3218340),
        ("p", "2026-03-25", "샘플상회 외상매출", 5618010),
        ("o", "2026-03-27", "샘플계란 1k*8팩외 2건", 732600),
    ]
    km = {"o": ("출고", "매출"), "r": ("반입", "매출"), "p": ("입금", "외상매출")}
    rows, bal = [], 0
    for k, d, desc, amt in script:
        if k == "p":
            bal -= amt
            rows.append(row(date=d, gubun=km[k][0], account=km[k][1], desc=desc, paid=amt, balance=bal))
        else:
            bal += amt
            rows.append(row(date=d, gubun=km[k][0], account=km[k][1], desc=desc, txn=amt, balance=bal))
    return rows


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for name, data in [("demo_detail.json", detail()), ("demo_summary.json", summary())]:
        (OUT / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        print(name, len(data), "rows")
