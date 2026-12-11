"""답마다 설명 (ADR-0025 8절): 설명의 inputs로 답을 다시 만들 수 있어야 한다."""

from datetime import date, timedelta

from flowdeck.brief.answers import brief_answers
from flowdeck.brief.cards import build_brief
from flowdeck.brief.explain import REPLAY, unanswered
from flowdeck.brief.render import render_markdown
from flowdeck.trust.card import FORBIDDEN

CHAINS = ("이마트", "현대백화점", "농협", "롯데슈퍼")
DATES = [(date(2026, 8, 7) + timedelta(days=14 * i)).isoformat() for i in range(8)]

BASE = {"이마트": 1000, "현대백화점": 1100, "농협": 900, "롯데슈퍼": 1050}


def price(good: str, chain: str, i: int) -> int | None:
    last = i == len(DATES) - 1
    p = BASE[chain] + {"g1": 0, "g2": 200, "g3": 400}[good]
    if chain == "롯데슈퍼" and i <= 2:
        p = round(p * 0.85)  # 위치 변화: 롯데슈퍼가 처음엔 쌌다
    if good == "g2" and last:
        p = {"이마트": 1320, "농협": 1170, "현대백화점": 1300, "롯데슈퍼": 1100}[chain]
    if good == "g3" and chain in ("농협", "이마트"):
        p = 1300  # 공동 1위
    return p


def rows():
    out = []
    for i, day in enumerate(DATES):
        for good in ("g1", "g2", "g3"):
            for chain in CHAINS:
                out.append(
                    {"date": day, "chain": chain, "store_id": f"{chain}1", "good_id": good,
                     "name": f"라면{good}", "category": "라면", "price": price(good, chain, i),
                     "sale": "N", "run_id": 7 if i == len(DATES) - 1 else 6,
                     "total_amount": 120 + 10 * int(good[1]), "total_unit": "g",
                     "base_amount": 100, "base_unit": "g"}
                )  # fmt: skip
        # 체인 두 곳뿐이라 카드 없음
        for chain in ("이마트", "농협"):
            out.append(
                {"date": day, "chain": chain, "store_id": f"{chain}1", "good_id": "g4",
                 "name": "라면g4", "category": "라면", "price": 500, "sale": "N"}
            )  # fmt: skip
    return out


def _expected(item) -> dict:
    value = dict(item.value)
    if item.insight == "unit_lowest":
        value["goods"] = [g["good_id"] for g in value["goods"]]
    if item.insight == "lowest_chain":
        value["chain"] = item.target["chain"]
    return value


def test_every_answer_replays_from_its_explanation():
    brief = build_brief(rows(), CHAINS)
    items = brief_answers(brief)
    seen = {i.insight for i in items}
    assert seen >= set(REPLAY), set(REPLAY) - seen
    for item in items:
        e = item.explanation
        assert e["text"] and e["rule"] and e["provenance"]["run_ids"] == [7]
        replayed = REPLAY[item.insight](e)
        expected = _expected(item)

        def norm(d):
            return {k: sorted(v) if isinstance(v, list) else v for k, v in d.items()}

        assert norm({k: expected[k] for k in replayed}) == norm(replayed), item.insight
        assert not [w for w in FORBIDDEN if w in e["text"]]


def test_counterfactual_changes_the_answer():
    brief = build_brief(rows(), CHAINS)
    checked = 0
    for item in brief_answers(brief):
        cf = item.explanation["counterfactual"]
        if item.insight not in ("current", "confirmed") or not cf:
            continue
        moved = {
            **item.explanation,
            "inputs": {
                **item.explanation["inputs"],
                "prices": [
                    {**p, "price": p["price"] - cf["drop"]} if p["chain"] == cf["chain"] else p
                    for p in item.explanation["inputs"]["prices"]
                ],
            },
        }
        assert cf["chain"] in REPLAY["current"](moved)["chains"]
        checked += 1
    assert checked


def test_texts():
    brief = build_brief(rows(), CHAINS)
    items = {
        (i.insight, i.target.get("good_id"), i.target.get("chain")): i for i in brief_answers(brief)
    }
    g1 = items[("confirmed", "g1", None)].explanation["text"]
    assert g1.startswith("농협이 가장 싸다(900원).")
    assert "두 번째인 이마트(1,000원)보다 100원(10.0%) 싸다" in g1
    assert "이마트가 100원 내리면 공동 1위가 된다" in g1
    g2 = items[("current", "g2", None)].explanation["text"]
    assert "롯데슈퍼가 가장 싸다" in g2 and "'이번 조사' 답이다" in g2
    g3 = items[("confirmed", "g3", None)].explanation["text"]
    assert g3.startswith("이마트·농협이 가장 싸다(1,300원).")
    rise = items[("rise_kept", "g2", "이마트")].explanation
    assert rise["contrast"]["margin"] > 0 and "인상 유지 예측은" in rise["text"]
    shift = items[("position_shift", None, "롯데슈퍼")].explanation
    assert "기준 2%p보다" in shift["text"]


def test_unanswered_reasons():
    brief = build_brief(rows(), CHAINS)
    missing = {m["good_id"]: m["reasons"] for m in unanswered(brief, ["라면"], [])}
    assert "체인이 2곳" in missing["g4"][0]
    assert any("확인된 최저가" in r for r in missing["g2"])
    assert "g1" not in missing


def test_brief_shows_why_for_interest():
    brief = build_brief(rows(), CHAINS)
    text = render_markdown(brief, "시험", keywords=["라면"])
    assert "### 왜 이 답인가" in text and "### 답하지 못한 것" in text
    assert "수집 실행 #7" in text
