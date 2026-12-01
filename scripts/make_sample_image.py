# -*- coding: utf-8 -*-
"""가상 장부 데이터(tests/fixtures/demo_*.json)로 실제 장부 캡처와 비슷한 크기의 PNG 를 만든다.
실제 장부 대신 비용 측정·화면 테스트에 쓴다. 결과 PNG 는 .gitignore 로 커밋되지 않는다.

사용법: python scripts/make_sample_image.py [detail|summary] [출력경로]
"""
import json
import pathlib
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "C:/Windows/Fonts/malgun.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
]

# 실제 장부 캡처 크기와 비슷하게 (상세형 약 1235x797, 요약형 약 650x780)
LAYOUTS = {
    "detail": {
        "size": (1235, 797),
        "cols": [("date", "날짜", 80), ("gubun", "구분", 40), ("account", "계정과목", 70), ("desc", "적요", 330),
                 ("qty", "수량", 60), ("price", "단가", 85), ("amount", "금액", 95), ("tax", "세액", 80),
                 ("txn", "거래금액", 105), ("paid", "결제액", 95), ("balance", "잔액", 115)],
        "src": "demo_detail.json",
    },
    "summary": {
        "size": (650, 780),
        "cols": [("date", "날짜", 80), ("gubun", "구분", 40), ("account", "계정과목", 70), ("desc", "적요", 180),
                 ("txn", "거래금액", 85), ("paid", "결제액", 80), ("balance", "잔액", 85)],
        "src": "demo_summary.json",
    },
}


def font(size):
    for p in FONT_CANDIDATES:
        if pathlib.Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def fmt(k, v):
    if v is None:
        return ""
    if k == "qty":
        return f"{v:,.2f}"
    if k == "price":
        return f"{v:,.1f}"
    if isinstance(v, (int, float)):
        return f"{v:,.0f}"
    return str(v)


def render(kind="detail") -> Image.Image:
    lay = LAYOUTS[kind]
    rows = json.loads((ROOT / "tests" / "fixtures" / lay["src"]).read_text(encoding="utf-8"))
    w, h = lay["size"]
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    f_title, f = font(18), font(11)
    d.text((w // 2, 18), "거 래 처 원 장 (가상 샘플)", font=f_title, fill="black", anchor="mt")
    d.text((10, 52), "거래처: (가상)샘플상사    기간: 2026-01-01 ~ 2026-01-31", font=f, fill="black")
    y, x0, rh = 74, 8, 19
    d.rectangle([x0, y, w - 8, y + rh], fill="#e6e6e6", outline="black")
    x = x0
    for k, label, cw in lay["cols"]:
        d.text((x + cw // 2, y + rh // 2), label, font=f, fill="black", anchor="mm")
        x += cw
    y += rh
    # 실제 장부처럼 한 쪽에 25~30줄이 되도록 샘플 행을 반복한다
    out = (rows * 3)[:28 if kind == "detail" else 32]
    for r in out:
        x = x0
        for k, _, cw in lay["cols"]:
            t = fmt(k, r.get(k))
            if k in ("desc", "account", "gubun", "date"):
                d.text((x + 3, y + rh // 2), t, font=f, fill="black", anchor="lm")
            else:
                d.text((x + cw - 3, y + rh // 2), t, font=f, fill="black", anchor="rm")
            x += cw
        d.line([x0, y + rh, w - 8, y + rh], fill="#bbbbbb")
        y += rh
        if y > h - 30:
            break
    return img


if __name__ == "__main__":
    kind = sys.argv[1] if len(sys.argv) > 1 else "detail"
    out = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else f"/tmp/sample_{kind}.png")
    render(kind).save(out)
    print(out)
