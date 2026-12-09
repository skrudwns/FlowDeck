"""레코드 → 상품별 카드. DB 없이 돈다."""

from collections import defaultdict
from dataclasses import dataclass
from statistics import median
from typing import Any

# AN-0008: 2024-11 ~ 2026-10 참가격 46개 조사일, 다음 조사일에도 맞은 비율
CONFIRMED_HIT_RATE = 0.845
CURRENT_HIT_RATE = 0.752
# 카드를 만들려면 이번 조사일에 가격이 있는 체인이 이만큼 있어야 한다 (AN-0008과 같다)
MIN_CHAINS = 3


@dataclass(frozen=True)
class ProductCard:
    good_id: str
    name: str
    category: str | None
    # 체인 → 가격 (같은 체인 점포 가격의 중앙값)
    prices: dict[str, float]
    previous: dict[str, float]
    # 이번 조사일에 가장 싼 체인들 (같은 가격이면 여럿)
    cheapest: tuple[str, ...]
    # 이전 조사일에도 가장 쌌던 체인들. 비어 있으면 확인되지 않음
    confirmed: tuple[str, ...]
    # 이전 조사일의 가장 싼 체인들
    previous_cheapest: tuple[str, ...]
    sale: dict[str, str]

    @property
    def low(self) -> float:
        return min(self.prices.values())

    @property
    def high(self) -> float:
        return max(self.prices.values())

    @property
    def gap(self) -> float:
        """가장 싼 가격이 나머지 체인 중앙값보다 몇 % 낮은가."""
        others = [p for c, p in self.prices.items() if c not in self.cheapest]
        if not others:
            return 0.0
        return 1 - self.low / median(others)

    @property
    def changed(self) -> bool:
        """이전 조사일과 가장 싼 체인이 겹치지 않는다."""
        return bool(self.previous_cheapest) and not set(self.cheapest) & set(self.previous_cheapest)


@dataclass(frozen=True)
class Brief:
    date: str
    previous_date: str
    cards: list[ProductCard]
    chains: tuple[str, ...]

    def count_by_chain(self) -> dict[str, tuple[int, int]]:
        """체인 → (확인된 최저가 상품 수, 이번 조사 최저가 상품 수)."""
        out = {c: [0, 0] for c in self.chains}
        for card in self.cards:
            for c in card.confirmed:
                out[c][0] += 1
            for c in card.cheapest:
                out[c][1] += 1
        return {c: (a, b) for c, (a, b) in out.items()}


def _cheapest(prices: dict[str, float]) -> tuple[str, ...]:
    if not prices:
        return ()
    low = min(prices.values())
    return tuple(c for c, p in prices.items() if p == low)


def build_brief(rows: list[dict[str, Any]], chains: tuple[str, ...]) -> Brief:
    """rows: chamgagyeok-prices 레코드. 조사일 두 개가 들어 있어야 한다."""
    dates = sorted({r["date"] for r in rows if r.get("date")})
    if len(dates) < 2:
        raise ValueError(f"조사일이 두 개 필요함: {dates}")
    previous_date, current = dates[-2], dates[-1]

    store_prices: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    names: dict[str, str] = {}
    categories: dict[str, str | None] = {}
    sales: dict[tuple[str, str], str] = {}
    for r in rows:
        if r.get("price") is None or not r.get("good_id") or r.get("chain") not in chains:
            continue
        good = r["good_id"]
        store_prices[(good, r["date"], r["chain"])].append(float(r["price"]))
        names.setdefault(good, r.get("name") or good)
        categories.setdefault(good, r.get("category"))
        if r["date"] == current and r.get("sale") == "Y":
            sales[(good, r["chain"])] = "Y"

    def chain_prices(good: str, day: str) -> dict[str, float]:
        return {
            c: median(store_prices[(good, day, c)])
            for c in chains
            if (good, day, c) in store_prices
        }

    cards = []
    for good in sorted(names, key=lambda g: (categories.get(g) or "", names[g])):
        now = chain_prices(good, current)
        if len(now) < MIN_CHAINS:
            continue
        before = chain_prices(good, previous_date)
        cheapest, previous_cheapest = _cheapest(now), _cheapest(before)
        cards.append(
            ProductCard(
                good_id=good,
                name=names[good],
                category=categories.get(good),
                prices=now,
                previous=before,
                cheapest=cheapest,
                confirmed=tuple(c for c in cheapest if c in previous_cheapest),
                previous_cheapest=previous_cheapest,
                sale={c: s for (g, c), s in sales.items() if g == good},
            )
        )
    return Brief(date=current, previous_date=previous_date, cards=cards, chains=chains)
