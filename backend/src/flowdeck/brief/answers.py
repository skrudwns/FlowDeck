"""브리프 → 답 항목 (ADR-0021 1단계).

답 항목은 "무엇에 답하는가(질문 틀) / 무엇에 대해(대상) / 값 / 얼마나 믿을 수 있나(종류, 등급,
근거)"를 한 줄로 가진다. 종류와 근거는 인사이트 목록(catalog.py)에서만 온다. 렌더러, 맞춤 브리프,
질문 API가 이것을 읽는다.

설명(explanation, ADR-0025 8절): 왜 이 답인가(입력), 두 번째 후보와의 차이(대비), 답이 바뀌는
조건(반사실), 출처. 답을 계산한 같은 값에서 만든다(explain.py).
"""

import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from flowdeck.brief import data_status, explain
from flowdeck.brief.cards import MIN_CHAINS, POSITION_SHIFT, RISE, Brief
from flowdeck.brief.catalog import CATALOG, PURPOSE_SCOPES, PURPOSES, VARIED_CHAINS
from flowdeck.brief.data_status import DataContext


@dataclass(frozen=True)
class AnswerItem:
    purpose: str
    insight: str
    # 무엇에 대해: {"good_id": ..., "name": ...} / {"chain": ...} / {"category": ..., "unit": ...}
    target: dict[str, Any]
    value: dict[str, Any]
    date: str
    extra: dict[str, Any] = field(default_factory=dict)
    explanation: dict[str, Any] = field(default_factory=dict)
    # 실제 성적 감시에서 강등한 카드면 그 근거 한 줄 (ADR-0025 5절). 적중률을 쓰지 않는다
    downgrade: str | None = None
    # 자료 상태 (ADR-0025 6절): 시의성, 정확성, 완전성, 비교 가능성, 명확성
    status: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        info = CATALOG[self.insight]  # 목록에 없는 인사이트는 만들 수 없다
        if self.purpose not in info.answers:
            raise ValueError(f"{self.insight}는 {self.purpose}에 답하지 않음")

    @property
    def kind(self) -> str:
        return "관측" if self.downgrade else CATALOG[self.insight].label

    @property
    def grade(self) -> str | None:
        info = CATALOG[self.insight]
        if info.kind == "observation" or info.observation_only or self.downgrade:
            return None
        return info.grade

    @property
    def chains(self) -> tuple[str, ...]:
        """이 답이 이름 붙인 체인."""
        if "chain" in self.target:
            return (self.target["chain"],)
        named = self.value.get("chains")
        return tuple(named) if isinstance(named, list) else ()

    @property
    def evidence(self) -> str:
        text = self.downgrade or CATALOG[self.insight].evidence()
        varied = [c for c in VARIED_CHAINS if c in self.chains]
        if varied:
            names = explain._josa("·".join(varied), "은", "는")
            text += f". {names} 점포마다 가격이 달라 조사한 점포 기준이다"
        if self.status.get("delayed") and not self.downgrade:
            age = self.status["timeliness"]["age_days"]
            text = f"자료 지연(마지막 조사일 {age}일 전). " + text
        return text

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("extra")
        data.update(
            purpose_name=PURPOSES[self.purpose],
            purpose_scope=PURPOSE_SCOPES.get(self.purpose),
            insight_name=CATALOG[self.insight].name,
            kind=self.kind,
            grade=self.grade,
            evidence=self.evidence,
            **self.extra,
        )
        return data


def _good(card) -> dict[str, Any]:
    return {"good_id": card.good_id, "name": card.name, "category": card.category}


def brief_answers(
    brief: Brief,
    downgrades: dict[str, str] | None = None,
    context: "DataContext | None" = None,
) -> list[AnswerItem]:
    """브리프 한 부를 답 항목으로. 브리프에 보이는 값과 같은 값만 담는다.

    downgrades: 실제 성적 감시에서 강등한 인사이트 → 근거 한 줄.
    context: 자료 상태 재료. 주면 답 항목마다 자료 상태를 붙인다(ADR-0025 6절).
    """
    downgrades = downgrades or {}
    base = data_status.brief_status(brief, context) if context else None
    items: list[AnswerItem] = []
    day = brief.date
    # 브리프가 인상 카드로 고른 (상품, 체인). 나머지 5% 이상 인상은 관측으로만 남긴다
    kept = {(r.card.good_id, r.chain) for r in brief.rises}

    source = explain.provenance(brief)

    def add(purpose, insight, target, value, why, **extra):
        why = {**why, "rule": CATALOG[insight].rule, "provenance": source}
        status = data_status.item_status(insight, target, brief, context, base) if context else {}
        items.append(
            AnswerItem(
                purpose, insight, target, value, day, extra, why, downgrades.get(insight), status
            )
        )

    for card in brief.cards:
        good = _good(card)
        insight = "confirmed" if card.confirmed else "current"
        add(
            "sourcing", insight, good,
            {
                "chains": list(card.confirmed or card.cheapest),
                "price": card.low,
                "sale": any(card.sale.get(c) == "Y" for c in card.cheapest),
            },
            explain.cheapest(card, brief),
        )  # fmt: skip
        add(
            "sourcing", "chain_prices", good,
            {"low": card.low, "high": card.high, "chains": len(card.prices),
             "gap": round(card.gap, 4), "prices": card.prices},
            explain.chain_prices(card),
        )  # fmt: skip
        if card.cheapest_regular is not None:
            add(
                "sourcing", "regular_compare", good,
                {"regular": card.cheapest_regular, "below": round(card.below_regular, 4)},
                explain.regular_compare(card),
            )  # fmt: skip
        if card.unit_price is not None:
            add(
                "substitute", "unit_price", good,
                {"unit_price": round(card.unit_price, 2), "unit": card.unit_label},
                explain.unit_price_of(card),
            )  # fmt: skip
        for chain, now in card.prices.items():
            before = card.previous.get(chain)
            if before is None or now < (1 + RISE) * before:
                continue
            insight = "rise_kept" if (card.good_id, chain) in kept else "price_change"
            add(
                "watch", insight, {**good, "chain": chain},
                {"before": before, "now": now, "change": round(now / before - 1, 4)},
                explain.price_rise(card, chain, brief, kept=insight == "rise_kept"),
            )  # fmt: skip

    groups = defaultdict(list)
    for card in brief.cards:
        if card.category and card.unit_label and card.unit_price is not None:
            groups[(card.category, card.unit_label)].append(card)
    for (category, unit), cards in sorted(groups.items()):
        if len(cards) < MIN_CHAINS:
            continue
        best = min(c.unit_price for c in cards)
        winners = [c for c in cards if c.unit_price == best]
        add(
            "substitute", "unit_lowest", {"category": category, "unit": unit},
            {"goods": [_good(c) for c in winners], "unit_price": round(best, 2),
             "of": len(cards)},
            explain.unit_lowest(cards, category, unit),
        )  # fmt: skip

    for chain, value in brief.positions.items():
        add(
            "sourcing", "chain_position", {"chain": chain}, {"log_ratio": round(value, 4)},
            explain.chain_position(brief, chain),
        )  # fmt: skip
    if brief.lowest_chain:
        add(
            "sourcing", "lowest_chain", {"chain": brief.lowest_chain}, {},
            explain.lowest_chain(brief),
        )  # fmt: skip
    for chain, delta in brief.position_change.items():
        if abs(delta) >= POSITION_SHIFT:
            add(
                "sourcing", "position_shift", {"chain": chain},
                {"change": round(delta, 4), "base_date": brief.position_base_date},
                explain.position_shift(brief, chain),
            )  # fmt: skip
    return items


def answers_json(items: list[AnswerItem]) -> str:
    return json.dumps([i.to_dict() for i in items], ensure_ascii=False, indent=1)
