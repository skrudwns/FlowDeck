"""원가 압력: 원료의 수입물가가 크게 오르면, 그 원료로 만드는 품목의 소비자물가가 12개월 안에 더
오르나 (AN-0013 S5, 검증됨).

원가 이력(`cost_series`, ADR-0024)의 수입물가지수(원화기준)로 AN-0013 규칙을 그대로 따른다.

- 사건 시작(m): 품목 지수의 6개월 변화 P(m) / P(m-6) - 1 ≥ 15%이고, 앞 12개월(m-12 ~ m-1)에
  사건 시작이 없다. 2010-07부터 차례로 찾는다(AN-0013과 같은 출발점이라 같은 사건이 나온다).
- 신호가 켜짐: 마지막 자료 달 L에서 사건 시작 m이 L-11 ~ L 안에 있다. 그 뒤 12개월(m+1 ~ m+12)이
  아직 다 지나지 않았다는 뜻이다.

소비자물가 품목은 참가격 분류와 이름이 같은 것만 잇는다. 참가격 "컵라면"은 소비자물가 "라면"에
든다고 본다. 소비자물가 "비스킷"과 이름이 같은 참가격 분류는 없다.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from flowdeck.models import CostSeries

SOURCE = "ecos"
THRESHOLD = 0.15
LOOKBACK = 6
QUIET = 12
HORIZON = 12
FIRST = (2010, 7)  # 첫 사건 달 (m-6이 2010-01)


@dataclass(frozen=True)
class Group:
    series: str
    name: str  # 수입물가 품목 이름
    material: str  # 사람이 읽는 원료
    items: tuple[str, ...]  # 짝지은 소비자물가 품목 (AN-0013 S5 짝 표)
    categories: tuple[str, ...]  # 이 품목에 드는 참가격 분류


GROUPS = (
    Group(
        "401Y015:101112AA/W", "맥류및잡곡", "밀·옥수수",
        ("밀가루", "부침가루", "국수", "라면", "파스타면", "빵", "비스킷", "물엿"),
        ("밀가루", "부침가루", "국수", "라면", "컵라면", "파스타면", "빵", "물엿"),
    ),
    Group(
        "401Y015:101113AA/W", "콩류", "대두",
        ("두부", "된장", "간장", "식용유"), ("두부", "된장", "간장", "식용유"),
    ),
    Group("401Y015:301141AA/W", "원당", "원당", ("설탕",), ("설탕",)),
)  # fmt: skip


def _index(d: date) -> int:
    return d.year * 12 + d.month - 1


def _month(i: int) -> str:
    return f"{i // 12}-{i % 12 + 1:02d}"


def load(session: Session) -> dict[str, dict[int, float]]:
    """수입물가 품목마다 {월 번호: 값}. 표가 없거나 읽지 못하면 빈 dict."""
    try:
        rows = session.execute(
            select(CostSeries.series, CostSeries.period, CostSeries.value).where(
                CostSeries.source == SOURCE, CostSeries.series.in_([g.series for g in GROUPS])
            )
        ).all()
    except SQLAlchemyError:
        session.rollback()
        return {}
    out: dict[str, dict[int, float]] = {}
    for series, period, value in rows:
        out.setdefault(series, {})[_index(period)] = value
    return out


def assess(values: dict[int, float]) -> dict[str, Any] | None:
    """한 품목의 마지막 자료 달, 6개월 변화, 마지막 사건 시작, 신호 여부."""
    if not values:
        return None
    last = max(values)
    start = FIRST[0] * 12 + FIRST[1] - 1
    events: list[int] = []
    for m in range(start, last + 1):
        a, b = values.get(m), values.get(m - LOOKBACK)
        if a is None or not b:
            continue
        if a / b - 1 >= THRESHOLD and not any(m - QUIET <= e < m for e in events):
            events.append(m)
    before = values.get(last - LOOKBACK)
    change = values[last] / before - 1 if before else None
    recent = events[-1] if events else None
    active = recent is not None and last - recent < HORIZON
    return {
        "last": _month(last),
        "change": change,
        "start": _month(recent) if recent is not None else None,
        "start_change": (
            values[recent] / values[recent - LOOKBACK] - 1 if recent is not None else None
        ),
        "until": _month(recent + HORIZON) if active else None,
        "active": active,
        "events": len(events),
    }


def signals(series: dict[str, dict[int, float]]) -> list[dict[str, Any]]:
    """GROUPS 순서대로. 자료가 없는 품목은 뺀다."""
    out = []
    for g in GROUPS:
        a = assess(series.get(g.series, {}))
        if a is None:
            continue
        out.append({
            "series": g.series, "name": g.name, "material": g.material,
            "items": list(g.items), "categories": list(g.categories), **a,
        })  # fmt: skip
    return out


def relevant(costs: list[dict[str, Any]], categories: set[str], everything: bool) -> list[dict]:
    """구독 상품 분류와 이어지는 품목. 모든 상품 설정이면 전부."""
    out = []
    for c in costs:
        matched = sorted(set(c["categories"]) & categories)
        if everything or matched:
            out.append({**c, "matched": matched})
    return out
