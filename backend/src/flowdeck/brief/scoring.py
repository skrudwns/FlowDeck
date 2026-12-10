"""브리프 카드를 기록하고 다음 조사일로 채점한다 (ADR-0020). 실제 성적 감시는 track_record.py.

카드의 적중률은 과거 자료로 잰 백테스트 값이다(AN-0010). 실제로 내보낸 카드가
다음 조사일에도 맞았는지 세어 브리프에 같이 보인다. 판정은 AN-0008과 같다:
- 다음 조사일에 체인 3곳 이상 가격이 있고, 카드가 이름 붙인 체인 중 하나라도 가격이 있어야 판정한다
- 이름 붙인 체인 중 하나가 다음 조사일에도 가장 싸면(공동 1위 포함) 맞음
"""

from collections import defaultdict
from datetime import date
from statistics import median

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from flowdeck.brief.cards import MIN_CHAINS, Brief
from flowdeck.brief.catalog import CATALOG, CATALOG_VERSION
from flowdeck.models import BriefClaim, PriceObservation

SEP = "·"
# 실제로 채점하는 카드 종류
SCORED_KINDS = ("confirmed", "current")


def _stated(kind: str, silent: frozenset[str]) -> dict:
    """내보낼 때 말한 적중률과 카드 목록 판 (ADR-0025 5절). 강등해 말하지 않았으면 비운다."""
    rate = None if kind in silent else CATALOG[kind].rate
    return {"stated_rate": rate, "catalog_version": CATALOG_VERSION}


def record_claims(session: Session, brief: Brief, silent: frozenset[str] = frozenset()) -> int:
    """브리프의 카드를 남긴다. 이미 있는 (조사일, 상품, 종류)는 그대로 둔다. 커밋은 부르는 쪽."""
    day = date.fromisoformat(brief.date)
    values = []
    for card in brief.cards:
        values.append(
            {"survey_date": day, "good_id": card.good_id, "kind": "current",
             "chains": SEP.join(card.cheapest), **_stated("current", silent)}
        )  # fmt: skip
        if card.confirmed:
            values.append(
                {"survey_date": day, "good_id": card.good_id, "kind": "confirmed",
                 "chains": SEP.join(card.confirmed), **_stated("confirmed", silent)}
            )  # fmt: skip
    if not values:
        return 0
    # 여러 행 INSERT는 rowcount가 -1로 올 수 있어 RETURNING으로 센다
    inserted = session.scalars(
        insert(BriefClaim)
        .values(values)
        .on_conflict_do_nothing(index_elements=["survey_date", "good_id", "kind"])
        .returning(BriefClaim.id)
    ).all()
    return len(inserted)


def _chain_prices(
    session: Session, day: date, goods: set[str], chains: tuple[str, ...]
) -> dict[str, dict[str, float]]:
    rows = session.execute(
        select(PriceObservation.good_id, PriceObservation.chain, PriceObservation.price).where(
            PriceObservation.survey_date == day,
            PriceObservation.good_id.in_(goods),
            PriceObservation.chain.in_(chains),
        )
    ).all()
    stores: dict[tuple[str, str], list[float]] = defaultdict(list)
    for good, chain, price in rows:
        stores[(good, chain)].append(price)
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for (good, chain), prices in stores.items():
        out[good][chain] = median(prices)
    return out


def judge(named: list[str], prices: dict[str, float]) -> bool | None:
    if len(prices) < MIN_CHAINS or not any(c in prices for c in named):
        return None
    low = min(prices.values())
    return any(prices.get(c) == low for c in named)


def score_claims(session: Session, chains: tuple[str, ...]) -> int:
    """다음 조사일이 들어온 채점 전 카드를 채점한다. 채점한 수. 커밋은 부르는 쪽."""
    pending = session.scalars(select(BriefClaim).where(BriefClaim.scored_date.is_(None))).all()
    if not pending:
        return 0
    dates = sorted(session.scalars(select(PriceObservation.survey_date).distinct()))
    by_next: dict[date, list[BriefClaim]] = defaultdict(list)
    for claim in pending:
        later = [d for d in dates if d > claim.survey_date]
        if later:
            by_next[later[0]].append(claim)
    for day, claims in by_next.items():
        prices = _chain_prices(session, day, {c.good_id for c in claims}, chains)
        for claim in claims:
            claim.scored_date = day
            claim.hit = judge(claim.chains.split(SEP), prices.get(claim.good_id, {}))
    return sum(len(c) for c in by_next.values())
