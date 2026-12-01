# -*- coding: utf-8 -*-
"""장부 사진 한 장을 변환할 때 드는 비용을 계산한다.

  python scripts/cost_check.py                 # 가상 장부 이미지 2종으로 추정 (키 없이)
  python scripts/cost_check.py a.png b.jpg     # 내 사진으로 추정
  ANTHROPIC_API_KEY=... python scripts/cost_check.py a.png          # 입력 토큰을 API 로 정확히 셈 (무료 count_tokens)
  ANTHROPIC_API_KEY=... python scripts/cost_check.py --real a.png   # 실제 변환 1회 (비용 발생) → 입력·출력 모두 실측

가격은 아래 PRICES 또는 환경변수 PRICE_IN, PRICE_OUT (100만 토큰당 달러), 환율은 KRW_PER_USD 로 바꿀 수 있다.
키 없이 추정할 때 이미지 토큰은 공식 계산식(가로×세로÷750), 글자 토큰은 범위로 어림한다.
"""
import base64
import io
import json
import math
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from PIL import Image  # noqa: E402

from app import extract  # noqa: E402

# 100만 토큰당 달러. 최신 가격은 https://docs.claude.com/en/docs/about-claude/pricing 에서 확인.
PRICES = {"claude-sonnet-5-5": (2.0, 10.0)}
KRW_PER_USD = float(os.environ.get("KRW_PER_USD", 1400))


def price_for(model):
    pin, pout = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    return float(os.environ.get("PRICE_IN", pin)), float(os.environ.get("PRICE_OUT", pout))


def text_tokens_range(s: str) -> tuple[int, int]:
    """한글은 글자당 0.7~1.5토큰, 그 밖의 글자는 4~3글자당 1토큰으로 어림한 범위."""
    ko = sum(1 for ch in s if "가" <= ch <= "힣")
    other = len(s) - ko
    return math.floor(ko * 0.7 + other / 4), math.ceil(ko * 1.5 + other / 3)


def won(usd):
    return f"${usd:.4f} (약 {usd * KRW_PER_USD:,.0f}원)"


def image_tokens(b64: str) -> tuple[int, tuple[int, int]]:
    img = Image.open(io.BytesIO(base64.b64decode(b64)))
    return math.ceil(img.width * img.height / 750), img.size


def estimate(path_or_img, rows_for_output=None, label=""):
    if isinstance(path_or_img, Image.Image):
        buf = io.BytesIO(); path_or_img.save(buf, format="PNG"); data = buf.getvalue()
    else:
        data = pathlib.Path(path_or_img).read_bytes()
    media, b64 = extract.prepare_image(data)
    itok, size = image_tokens(b64)
    # 모델에 보내는 글자: 지시문 + 도구 정의(JSON). 도구 사용 시 API 가 덧붙이는 시스템 지시문(수백 토큰)도 범위에 넣는다.
    lo, hi = text_tokens_range(extract.PROMPT + json.dumps(extract.TOOL, ensure_ascii=False))
    in_lo, in_hi = itok + lo + 250, itok + hi + 450
    model = os.environ.get("MODEL", extract.DEFAULT_MODEL)
    pin, pout = price_for(model)
    print(f"\n[{label or path_or_img}] 보내는 이미지 {size[0]}x{size[1]} → 이미지 토큰 약 {itok:,}")
    print(f"  입력 토큰 추정: {in_lo:,} ~ {in_hi:,}")
    if rows_for_output is not None:
        out_json = json.dumps({"rows": rows_for_output}, ensure_ascii=False)
        olo, ohi = text_tokens_range(out_json)
        print(f"  출력: {len(rows_for_output)}줄, JSON {len(out_json):,}자 → 출력 토큰 추정 {olo:,} ~ {ohi:,}")
        c_lo = in_lo * pin / 1e6 + olo * pout / 1e6
        c_hi = in_hi * pin / 1e6 + ohi * pout / 1e6
        print(f"  한 장 비용 ({model}, 입력 ${pin}/출력 ${pout} per 1M): {won(c_lo)} ~ {won(c_hi)}")
        print(f"  하루 한도 150장을 다 써도 최대 {won(c_hi * 150)}")
    return media, b64, model


def exact(path, real=False):
    import anthropic
    client = anthropic.Anthropic()
    media, b64, model = estimate(path, label=str(path))
    content = [{"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}},
               {"type": "text", "text": extract.PROMPT}]
    kw = dict(model=model, tools=[extract.TOOL], tool_choice={"type": "tool", "name": "save_rows"},
              messages=[{"role": "user", "content": content}])
    n = client.messages.count_tokens(**kw).input_tokens
    pin, pout = price_for(model)
    print(f"  입력 토큰 (API 실측): {n:,} → {won(n * pin / 1e6)}")
    if real:
        extract._client = client
        r = extract.call_model(media, b64)
        u = r["usage"]
        cost = u["input_tokens"] * pin / 1e6 + u["output_tokens"] * pout / 1e6
        print(f"  실제 변환: {len(r['rows'])}줄, 입력 {u['input_tokens']:,} / 출력 {u['output_tokens']:,} 토큰 → {won(cost)}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    real = "--real" in sys.argv
    print(f"환율 가정: 1달러 = {KRW_PER_USD:,.0f}원")
    if os.environ.get("ANTHROPIC_API_KEY") and args:
        for a in args:
            exact(a, real=real)
    elif args:
        for a in args:
            estimate(a, rows_for_output=None)
        print("\n(출력 토큰은 사진 속 줄 수에 달려 있어 키 없이는 셀 수 없습니다. --real 로 실측하세요.)")
    else:
        from make_sample_image import LAYOUTS, render
        for kind, label in (("detail", "가상 장부: 품목 상세형"), ("summary", "가상 장부: 거래 요약형")):
            rows = json.loads((ROOT / "static" / LAYOUTS[kind]["src"]).read_text(encoding="utf-8"))
            rows = (rows * 3)[:28 if kind == "detail" else 32]  # 그림에 그린 줄과 같게
            estimate(render(kind), rows_for_output=rows, label=label)
