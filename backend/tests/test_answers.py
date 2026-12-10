import json

import pytest
from test_brief import CHAINS, NOW, PREV, rows_for, sample

from flowdeck.brief.answers import AnswerItem, answers_json, brief_answers
from flowdeck.brief.cards import build_brief


def by(items, insight):
    return [i for i in items if i.insight == insight]


def test_brief_answers_match_cards():
    brief = build_brief(sample(), CHAINS)
    items = brief_answers(brief)
    sourcing = by(items, "confirmed") + by(items, "current")
    # 카드마다 최저가 체인 답이 하나씩
    assert len(sourcing) == len(brief.cards)
    first = next(i for i in sourcing if i.target["good_id"] == "1")
    assert first.insight == "confirmed" and first.kind == "검증된 예측"
    assert first.value == {"chains": ["A"], "price": 900, "sale": True}
    assert first.grade == "verified" and "84.7%" in first.evidence
    assert len(by(items, "chain_prices")) == len(brief.cards)
    assert all(i.kind == "관측" for i in by(items, "chain_prices"))
    assert by(items, "lowest_chain")[0].kind == "관측"


def test_rises_and_price_changes():
    rows = rows_for("1", PREV, {"A": 1000, "B": 1000, "C": 1000})
    rows += rows_for("1", NOW, {"A": 1100, "B": 1000, "C": 1000})
    items = brief_answers(build_brief(rows, CHAINS))
    # A는 브리프 인상 카드 체인(이마트·현대백화점)이 아니라 관측으로만
    change = by(items, "price_change")
    assert [(i.target["chain"], i.value["change"]) for i in change] == [("A", 0.1)]
    assert change[0].kind == "관측" and not by(items, "rise_kept")


def test_unit_lowest_needs_three_goods():
    size = {"total_amount": 100.0, "total_unit": "G", "base_amount": 100.0, "base_unit": "G"}
    rows = []
    for good, price in (("1", 1000), ("2", 900)):
        for day in (PREV, NOW):
            rows += [r | size for r in rows_for(good, day, {"A": price, "B": 1200, "C": 1300})]
    assert not by(brief_answers(build_brief(rows, CHAINS)), "unit_lowest")
    for day in (PREV, NOW):
        rows += [r | size for r in rows_for("3", day, {"A": 800, "B": 1200, "C": 1300})]
    best = by(brief_answers(build_brief(rows, CHAINS)), "unit_lowest")
    assert len(best) == 1 and best[0].value["goods"][0]["good_id"] == "3"
    assert best[0].value["of"] == 3 and best[0].purpose == "substitute"


def test_item_rules_and_json():
    with pytest.raises(KeyError):
        AnswerItem("sourcing", "next_month_price", {}, {}, NOW)
    with pytest.raises(ValueError):
        AnswerItem("watch", "unit_lowest", {}, {}, NOW)
    data = json.loads(answers_json(brief_answers(build_brief(sample(), CHAINS))))
    assert {"purpose_name", "insight_name", "kind", "grade", "evidence", "date"} <= set(data[0])
    assert data[0]["purpose_name"] == "대형 체인 소매가 비교"
    assert "매입가는 답하지 않는다" in data[0]["purpose_scope"]


def test_varied_chains_say_surveyed_stores():
    # 점포마다 가격이 다른 체인을 이름 붙인 답은 조사한 점포 기준이라고 적는다 (AN-0014)
    lotte = AnswerItem("sourcing", "current", {"good_id": "1"}, {"chains": ["롯데슈퍼"]}, NOW)
    assert lotte.evidence.endswith("롯데슈퍼는 점포마다 가격이 달라 조사한 점포 기준이다")
    both = AnswerItem("sourcing", "chain_position", {"chain": "농협"}, {}, NOW)
    assert both.evidence.endswith("농협은 점포마다 가격이 달라 조사한 점포 기준이다")
    emart = AnswerItem("sourcing", "current", {"good_id": "1"}, {"chains": ["이마트"]}, NOW)
    assert "조사한 점포" not in emart.evidence
