import csv
import io

import pytest

from flowdeck.brief.cards import build_brief
from flowdeck.brief.render import render_csv, render_markdown

CHAINS = ("A", "B", "C", "D")


def rows_for(good, day, prices, name=None, sale=None):
    out = []
    for chain, values in prices.items():
        for i, price in enumerate(values if isinstance(values, list) else [values]):
            out.append(
                {
                    "date": day,
                    "chain": chain,
                    "store_id": f"{chain}{i}",
                    "good_id": good,
                    "name": name or f"상품{good}",
                    "category": "라면",
                    "price": price,
                    "sale": (sale or {}).get(chain),
                }
            )
    return out


PREV, NOW = "2026-11-20", "2026-12-04"


def sample():
    return (
        # 1: A가 두 번 연속 가장 쌈 → 확인됨
        rows_for("1", PREV, {"A": 900, "B": 1000, "C": 1100})
        + rows_for("1", NOW, {"A": 900, "B": 1000, "C": 1200}, sale={"A": "Y"})
        # 2: B → C로 바뀜. C는 점포 두 곳 중앙값
        + rows_for("2", PREV, {"A": 500, "B": 400, "C": 600})
        + rows_for("2", NOW, {"A": 500, "B": 450, "C": [300, 500]})
        # 3: 체인 두 곳뿐이라 카드 없음
        + rows_for("3", NOW, {"A": 100, "B": 200})
        # 4: 공동 1위 A·D, 이전엔 D만
        + rows_for("4", PREV, {"A": 210, "D": 200, "B": 300})
        + rows_for("4", NOW, {"A": 200, "D": 200, "B": 300})
    )


def test_cards():
    brief = build_brief(sample(), CHAINS)
    assert (brief.date, brief.previous_date) == (NOW, PREV)
    cards = {c.good_id: c for c in brief.cards}
    assert set(cards) == {"1", "2", "4"}

    one = cards["1"]
    assert one.cheapest == ("A",) and one.confirmed == ("A",) and not one.changed
    assert one.gap == pytest.approx(1 - 900 / 1100)
    assert one.sale == {"A": "Y"}

    two = cards["2"]
    assert two.prices["C"] == 400
    assert two.cheapest == ("C",) and two.confirmed == () and two.changed
    assert two.previous_cheapest == ("B",)

    four = cards["4"]
    assert four.cheapest == ("A", "D") and four.confirmed == ("D",) and not four.changed
    assert brief.count_by_chain() == {"A": (1, 2), "B": (0, 0), "C": (0, 1), "D": (1, 1)}


def test_needs_two_survey_dates():
    with pytest.raises(ValueError):
        build_brief(rows_for("1", NOW, {"A": 1, "B": 2, "C": 3}), CHAINS)


def test_markdown_and_csv():
    brief = build_brief(sample(), CHAINS)
    text = render_markdown(brief, "run 7", keywords=["상품2"])
    assert text.startswith(f"# 생필품 가격 브리프: {NOW} 조사")
    assert "## 관심 상품 (1개)" in text
    assert "| 상품2 | C (이번 조사) | 400원 | - | - | 400원 ~ 500원 (3곳) | 16% 낮음 |" in text
    assert "| 상품1 | A (확인됨) | 900원 (세일 표기) |" in text
    assert "| 상품2 | B | C | 400원 |" in text
    assert "84.5%가 그대로" in text and "75.2%가 그대로" in text
    assert "출처: 한국소비자원 참가격" in text

    table = list(csv.DictReader(io.StringIO(render_csv(brief))))
    assert [r["good_id"] for r in table] == ["1", "2", "4"]
    assert table[2]["cheapest"] == "A·D" and table[2]["price_C"] == ""


def test_unit_price_regular_price_and_ranking():
    days = ["2026-09-25", "2026-10-09", "2026-10-23", "2026-11-06", PREV, NOW]
    size = {"total_amount": 600.0, "total_unit": "G", "base_amount": 100.0, "base_unit": "G"}
    rows = []
    # 상품 7: A의 평소 가격 5,000원(세일 표기 Y인 4,000원은 빼고 셈), 이번에 4,000원
    a_prices = [(5000, "N"), (4000, "Y"), (5000, "N"), (5000, None), (4500, "N"), (4000, None)]
    for day, (price, sale) in zip(days, a_prices, strict=True):
        prices = {"A": price, "B": 5200, "C": 5400}
        for r in rows_for("7", day, prices, name="라면 큰", sale={"A": sale}):
            rows.append(r | size)
    # 같은 분류의 다른 상품 8: 300g, 1,950원 → 100g당 650원
    for day in (PREV, NOW):
        for r in rows_for("8", day, {"A": 2100, "B": 1950, "C": 2200}, name="라면 작은"):
            rows.append(r | size | {"total_amount": 300.0})
    brief = build_brief(rows, CHAINS)
    big = next(c for c in brief.cards if c.good_id == "7")
    assert big.unit_price == pytest.approx(4000 / 6)
    assert big.unit_label == "100g당"
    assert big.regular["A"] == 5000
    assert big.below_regular == pytest.approx(0.2)

    text = render_markdown(brief, "run 1", keywords=["라면 큰"])
    assert "| 라면 큰 | A (확인됨) | 4,000원 | 100g당 667원 | 평소 5,000원보다 20% 낮음 |" in text
    assert "### 라면 (100g당, 2개 중 2개)" in text
    assert "| 1 | 라면 작은 | B | 1,950원 | 100g당 650원 |" in text
    assert "| 2 | 라면 큰 | A | 4,000원 | 100g당 667원 |" in text
