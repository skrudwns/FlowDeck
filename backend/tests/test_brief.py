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
    assert "| 상품2 | C (이번 조사) | 400원 | 400원 ~ 500원 (3곳) | 16% 낮음 |" in text
    assert "| 상품1 | A (확인됨) | 900원 (세일 표기) |" in text
    assert "| 상품2 | B | C | 400원 |" in text
    assert "84.5%가 그대로" in text and "75.2%가 그대로" in text
    assert "출처: 한국소비자원 참가격" in text

    table = list(csv.DictReader(io.StringIO(render_csv(brief))))
    assert [r["good_id"] for r in table] == ["1", "2", "4"]
    assert table[2]["cheapest"] == "A·D" and table[2]["price_C"] == ""
