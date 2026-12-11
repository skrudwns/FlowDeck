"""레코드 → 상품별 카드. DB 없이 돈다."""

import math
from collections import defaultdict
from dataclasses import dataclass, field
from statistics import median
from typing import Any

from flowdeck.chamgagyeok.derive import REGULAR_WINDOW, regular_price, unit_label, unit_price

# 카드를 만들려면 이번 조사일에 가격이 있는 체인이 이만큼 있어야 한다 (AN-0008과 같다)
MIN_CHAINS = 3

# 카드의 적중률과 등급은 flowdeck.brief.catalog에 있다 (AN-0010)
# 위치 변화는 몇 번 전 조사와 비교하나, 몇 %p부터 말하나
POSITION_LOOKBACK = 6
POSITION_SHIFT = 0.02
RISE_CHAINS = ("이마트", "현대백화점")
RISE = 0.05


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
    # 아래는 설명용 (ADR-0025 8절): 답을 계산한 같은 값
    # 체인 → 이번 조사일 점포 수
    stores: dict[str, int] = field(default_factory=dict)
    # 체인 → 평소 가격을 잰 (조사일, 가격, 세일 여부), 오래된 것부터
    regular_history: dict[str, tuple[tuple[str, float, bool | None], ...]] = field(
        default_factory=dict
    )
    # 용량 (총량, 총량 단위, 기준량, 기준량 단위). 모르면 None
    size: tuple | None = None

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
class Rise:
    card: ProductCard
    chain: str
    before: float
    now: float

    @property
    def change(self) -> float:
        return self.now / self.before - 1


@dataclass(frozen=True)
class Brief:
    date: str
    previous_date: str
    cards: list[ProductCard]
    chains: tuple[str, ...]
    # 체인 → 시장 중앙값 대비 위치(로그 평균, AN-0009). 0이면 중앙값과 같다
    positions: dict[str, float] = field(default_factory=dict)
    # 체인 → POSITION_LOOKBACK번 전 조사보다 위치가 얼마나 바뀌었나. 비교할 조사일이 없으면 빈 dict
    position_change: dict[str, float] = field(default_factory=dict)
    position_base_date: str | None = None
    # 이마트·현대백화점에서 이전 조사보다 5% 이상 오른 가격 (AN-0009 C4')
    rises: list[Rise] = field(default_factory=list)
    # 카드를 만들지 못한 상품: goodId → (이름, 이번 조사에 가격이 있는 체인 수)
    skipped: dict[str, tuple[str, int]] = field(default_factory=dict)
    # 이번 조사일 관측이 온 수집 실행 (출처 추적, ADR-0025 8절)
    run_ids: tuple[int, ...] = ()
    # 체인 → 위치 변화의 기준 조사일 위치
    position_base: dict[str, float] = field(default_factory=dict)
    # 이번 조사일 자료의 크기 (완전성, ADR-0025 6절): 가격이 있는 체인·점포·상품 수
    chains_priced: int = 0
    stores_priced: int = 0
    goods_priced: int = 0

    @property
    def lowest_chain(self) -> str | None:
        return min(self.positions, key=self.positions.get) if self.positions else None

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


def chain_positions(
    prices_by_good: dict[str, dict[str, float]], chains: tuple[str, ...]
) -> dict[str, float]:
    """체인마다 (체인 가격 / 체인 간 중앙값)의 로그 평균. 체인 3곳 이상 가격이 있는 상품만."""
    logs: dict[str, list[float]] = defaultdict(list)
    for prices in prices_by_good.values():
        if len(prices) < MIN_CHAINS:
            continue
        mid = median(prices.values())
        for chain, price in prices.items():
            logs[chain].append(math.log(price / mid))
    return {c: sum(v) / len(v) for c in chains if (v := logs.get(c))}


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
    skipped: dict[str, tuple[str, int]] = {}
    for good in sorted(names, key=lambda g: (categories.get(g) or "", names[g])):
        now = chain_prices(good, current)
        if len(now) < MIN_CHAINS:
            skipped[good] = (names[good], len(now))
            continue
        before = chain_prices(good, previous_date)
        cheapest, previous_cheapest = _cheapest(now), _cheapest(before)
        regular = {}
        regular_history = {}
        for c in now:
            dated = [
                (d, median(store_prices[(good, d, c)]), chain_sale.get((good, d, c)))
                for d in dates
                if (good, d, c) in store_prices
            ]
            value = regular_price([(price, sale) for _, price, sale in dated])
            regular_history[c] = tuple(dated[-REGULAR_WINDOW:])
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
                stores={c: len(store_prices[(good, current, c)]) for c in now},
                regular_history=regular_history,
                size=size if size[0] else None,
            )
        )

    def positions_at(day: str) -> dict[str, float]:
        return chain_positions({g: chain_prices(g, day) for g in names}, chains)

    positions = positions_at(current)
    change: dict[str, float] = {}
    base_date = None
    base: dict[str, float] = {}
    if len(dates) > POSITION_LOOKBACK:
        base_date = dates[-1 - POSITION_LOOKBACK]
        base = positions_at(base_date)
        change = {c: positions[c] - base[c] for c in positions if c in base}
    rises = [
        Rise(card, chain, card.previous[chain], card.prices[chain])
        for card in cards
        for chain in RISE_CHAINS
        if chain in card.prices
        and chain in card.previous
        and card.prices[chain] >= (1 + RISE) * card.previous[chain]
    ]
    return Brief(
        date=current,
        previous_date=previous_date,
        cards=cards,
        chains=chains,
        positions=positions,
        position_change=change,
        position_base_date=base_date,
        rises=rises,
        skipped=skipped,
        run_ids=tuple(
            sorted({r["run_id"] for r in rows if r.get("date") == current and r.get("run_id")})
        ),
        position_base={c: base[c] for c in change},
        chains_priced=len({c for (_, d, c) in store_prices if d == current}),
        stores_priced=len(
            {
                r["store_id"]
                for r in rows
                if r.get("date") == current
                and r.get("price") is not None
                and r.get("chain") in chains
                and r.get("store_id")
            }
        ),
        goods_priced=len({g for (g, d, _) in store_prices if d == current}),
    )
