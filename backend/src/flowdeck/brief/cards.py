"""레코드 → 상품별 카드. DB 없이 돈다."""

from collections import defaultdict
from dataclasses import dataclass
from statistics import median
from typing import Any

from flowdeck.chamgagyeok.derive import regular_price, unit_label, unit_price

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
    # 가장 싼 가격의 기준량당 가격과 기준량 이름 (예: "100g당"). 용량을 모르면 None
    unit_price: float | None = None
    unit_label: str | None = None
    # 체인 → 평소 가격 (최근 조사에서 세일 표기가 아닌 가격 중 가장 흔한 값, ADR-0019)
    regular: dict[str, float] | None = None

    @property
    def cheapest_regular(self) -> float | None:
        """가장 싼 체인의 평소 가격. 공동 1위면 평소 가격이 있는 첫 체인."""
        for c in self.cheapest:
            if self.regular and c in self.regular:
                return self.regular[c]
        return None

    @property
    def below_regular(self) -> float | None:
        """가장 싼 가격이 그 체인 평소 가격보다 몇 % 낮은가. 평소보다 비싸면 음수."""
        regular = self.cheapest_regular
        return None if regular is None else 1 - self.low / regular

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
    """rows: 관측(레코드 모양). 조사일이 두 개 이상 있어야 한다.

    카드는 마지막 두 조사일로 만들고, 평소 가격은 들어 있는 조사일 전체(최근 몇 번)로 본다.
    """
    dates = sorted({r["date"] for r in rows if r.get("date")})
    if len(dates) < 2:
        raise ValueError(f"조사일이 두 개 필요함: {dates}")
    previous_date, current = dates[-2], dates[-1]

    store_prices: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    names: dict[str, str] = {}
    categories: dict[str, str | None] = {}
    sales: dict[tuple[str, str], str] = {}
    # (상품, 조사일, 체인) → 세일 표기. 점포 하나라도 Y면 Y, N만 있으면 N
    chain_sale: dict[tuple[str, str, str], bool] = {}
    units: dict[str, tuple] = {}
    for r in rows:
        if r.get("price") is None or not r.get("good_id") or r.get("chain") not in chains:
            continue
        good = r["good_id"]
        store_prices[(good, r["date"], r["chain"])].append(float(r["price"]))
        names.setdefault(good, r.get("name") or good)
        categories.setdefault(good, r.get("category"))
        if r["date"] == current and r.get("sale") == "Y":
            sales[(good, r["chain"])] = "Y"
        key = (good, r["date"], r["chain"])
        if r.get("sale") == "Y":
            chain_sale[key] = True
        elif r.get("sale") == "N":
            chain_sale.setdefault(key, False)
        if r.get("total_amount") and good not in units:
            units[good] = tuple(
                r.get(k) for k in ("total_amount", "total_unit", "base_amount", "base_unit")
            )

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
        regular = {}
        for c in now:
            history = [
                (median(store_prices[(good, d, c)]), chain_sale.get((good, d, c)))
                for d in dates
                if (good, d, c) in store_prices
            ]
            value = regular_price(history)
            if value is not None:
                regular[c] = value
        size = units.get(good, (None, None, None, None))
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
                unit_price=unit_price(min(now.values()), *size),
                unit_label=unit_label(size[2], size[3]),
                regular=regular,
            )
        )
    return Brief(date=current, previous_date=previous_date, cards=cards, chains=chains)
