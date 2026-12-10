"""답마다 설명 (ADR-0025 8절).

- 해석 가능한 규칙만: 답은 최솟값, 중앙값, 비율로 만든다. 설명은 답을 계산한 같은 값(브리프)에서
  만들고, 설명 문장은 정해진 틀로 쓴다. 언어 모델은 쓰지 않는다.
- 대비: 두 번째 후보, 또는 문턱과의 차이.
- 반사실: 무엇이 얼마나 바뀌면 답이 바뀌나.
- 출처: 조사일, 수집 실행, 자료 검사, 출처.
- 답하지 않은 이유도 설명이다(`unanswered`).

설명 충실도: REPLAY의 함수가 설명의 inputs에 규칙을 다시 적용해 답의 값을 만든다. 테스트가 답의
값과 같은지 본다.
"""

import math
from typing import Any

from flowdeck.brief.cards import MIN_CHAINS, POSITION_SHIFT, RISE, RISE_CHAINS, Brief, ProductCard
from flowdeck.brief.catalog import DATA_SOURCES
from flowdeck.chamgagyeok.derive import REGULAR_MIN, REGULAR_WINDOW, regular_price, unit_price


def _won(x: float) -> str:
    return f"{x:,.0f}원"


def _names(chains) -> str:
    return "·".join(chains)


def _josa(word: str, with_final: str, without_final: str) -> str:
    """받침이 있으면 with_final("이"), 없으면 without_final("가")을 붙인다."""
    last = word[-1] if word else ""
    has_final = "가" <= last <= "힣" and (ord(last) - ord("가")) % 28 != 0
    return word + (with_final if has_final else without_final)


def _ga(word: str) -> str:
    return _josa(word, "이", "가")


def provenance(brief: Brief) -> dict[str, Any]:
    runs = ", ".join(f"#{r}" for r in brief.run_ids) or "기록 없음"
    return {
        "survey_date": brief.date,
        "previous_date": brief.previous_date,
        "run_ids": list(brief.run_ids),
        "checks": "자료 검사를 통과한 수집 실행만 관측 테이블에 들어간다(ADR-0015, ADR-0018)",
        "source": DATA_SOURCES["chamgagyeok"],
        "text": f"{brief.date} 조사, 수집 실행 {runs}(자료 검사 통과), 한국소비자원 참가격",
    }


def _explanation(inputs, text, contrast=None, counterfactual=None) -> dict[str, Any]:
    return {"inputs": inputs, "contrast": contrast, "counterfactual": counterfactual, "text": text}


# ---------- 상품 단위 ----------


def cheapest(card: ProductCard, brief: Brief) -> dict[str, Any]:
    """이번 조사 최저가 체인 / 확인된 최저가 체인."""
    ordered = sorted(card.prices.items(), key=lambda kv: (kv[1], kv[0]))
    inputs: dict[str, Any] = {
        "prices": [{"chain": c, "price": p, "stores": card.stores.get(c)} for c, p in ordered],
        "previous_prices": [
            {"chain": c, "price": p}
            for c, p in sorted(card.previous.items(), key=lambda kv: (kv[1], kv[0]))
        ],
    }
    named = card.confirmed or card.cheapest
    low = card.low
    stores = card.stores.get(named[0])
    store_text = f", 점포 {stores}곳 중앙값" if stores and stores > 1 else ""
    parts = [f"{_ga(_names(named))} 가장 싸다({_won(low)}{store_text})."]
    others = [(c, p) for c, p in ordered if c not in card.cheapest]
    tied = [c for c in card.cheapest if c not in named]
    if tied:
        parts.append(f"이번 조사에는 {_names(tied)}도 같은 가격이다.")
    contrast = counterfactual = None
    if others:
        chain, price = others[0]
        diff = price - low
        contrast = {"chain": chain, "price": price, "diff": diff, "ratio": round(diff / price, 4)}
        counterfactual = {"chain": chain, "drop": diff, "result": "공동 1위"}
        parts.append(f"두 번째인 {chain}({_won(price)})보다 {_won(diff)}({diff / price:.1%}) 싸다.")
        parts.append(f"{_ga(chain)} {_won(diff)} 내리면 공동 1위가 된다.")
    if card.confirmed:
        prev = card.previous[card.confirmed[0]]
        parts.append(f"직전 조사({brief.previous_date})에도 가장 쌌다({_won(prev)}).")
    elif card.previous_cheapest:
        prev = card.previous[card.previous_cheapest[0]]
        parts.append(
            f"직전 조사({brief.previous_date})에는 {_ga(_names(card.previous_cheapest))} 가장 쌌다"
            f"({_won(prev)}). 그래서 두 조사 연속이 아니라 '이번 조사' 답이다."
        )
    return _explanation(inputs, " ".join(parts), contrast, counterfactual)


def chain_prices(card: ProductCard) -> dict[str, Any]:
    ordered = sorted(card.prices.items(), key=lambda kv: (kv[1], kv[0]))
    inputs = {
        "prices": [{"chain": c, "price": p, "stores": card.stores.get(c)} for c, p in ordered]
    }
    text = (
        f"체인 {len(ordered)}곳 가격(체인마다 점포 가격의 중앙값): "
        + ", ".join(f"{c} {_won(p)}" for c, p in ordered)
        + "."
    )
    return _explanation(inputs, text)


def regular_compare(card: ProductCard) -> dict[str, Any]:
    chain = next(c for c in card.cheapest if card.regular and c in card.regular)
    history = card.regular_history[chain]
    regular, low = card.regular[chain], card.low
    inputs = {
        "chain": chain,
        "now": low,
        "history": [{"date": d, "price": p, "sale": s} for d, p, s in history],
    }
    plain = [p for _, p, s in history if s is not True]
    below = 1 - low / regular
    word = "싸다" if below > 0 else "비싸다"
    text = (
        f"{chain}의 평소 가격 {_won(regular)}: 최근 {len(history)}번 조사 중 세일 표기가 아닌 가격 "
        f"{len(plain)}개({', '.join(_won(p) for p in plain)}) 중 가장 자주 나온 값. "
        f"지금 {_won(low)}은 평소보다 {abs(below):.1%} {word}."
    )
    contrast = {"regular": regular, "diff": regular - low, "below": round(below, 4)}
    return _explanation(inputs, text, contrast)


def unit_price_of(card: ProductCard) -> dict[str, Any]:
    total, total_unit, base, base_unit = card.size
    inputs = {
        "price": card.low,
        "size": {"total": total, "total_unit": total_unit, "base": base, "base_unit": base_unit},
    }
    text = (
        f"가장 싼 가격 {_won(card.low)}을 용량 {total:g}{total_unit}로 나눠 "
        f"{card.unit_label} 가격 {_won(card.unit_price)}으로 바꿨다."
    )
    return _explanation(inputs, text)


def price_rise(card: ProductCard, chain: str, brief: Brief, kept: bool) -> dict[str, Any]:
    before, now = card.previous[chain], card.prices[chain]
    change = now / before - 1
    inputs = {"chain": chain, "before": before, "now": now, "previous_date": brief.previous_date}
    contrast = {"threshold": RISE, "margin": round(change - RISE, 4)}
    text = (
        f"{chain}: 직전 조사({brief.previous_date}) {_won(before)} → 이번 {_won(now)}, "
        f"{change:+.1%}. 기준 {RISE:.0%}보다 {(change - RISE) * 100:.1f}%p 높다."
    )
    counterfactual = {"text": f"오른 비율이 {RISE:.0%} 밑이었다면 답에 넣지 않았다"}
    if kept:
        text += f" 인상 유지 예측은 {_names(RISE_CHAINS)}에만 낸다(AN-0009 C4')."
    return _explanation(inputs, text, contrast, counterfactual)


# ---------- 분류, 체인 단위 ----------


def unit_lowest(cards: list[ProductCard], category: str, unit: str) -> dict[str, Any]:
    ordered = sorted(cards, key=lambda c: (c.unit_price, c.name))
    inputs = {
        "goods": [
            {"good_id": c.good_id, "name": c.name, "unit_price": round(c.unit_price, 2)}
            for c in ordered
        ]
    }
    best = ordered[0].unit_price
    winners = [c for c in ordered if c.unit_price == best]
    others = [c for c in ordered if c.unit_price != best]
    parts = [
        f"{category} 상품 {len(ordered)}개의 {unit} 가격 중 "
        f"{_ga(', '.join(c.name for c in winners))} 가장 싸다({_won(best)})."
    ]
    contrast = counterfactual = None
    if others:
        second = others[0]
        diff = second.unit_price - best
        contrast = {"good_id": second.good_id, "unit_price": round(second.unit_price, 2),
                    "diff": round(diff, 2)}  # fmt: skip
        counterfactual = {"good_id": second.good_id, "drop": round(diff, 2), "result": "공동 1위"}
        parts.append(
            f"두 번째 {second.name}({_won(second.unit_price)})와 {unit} {_won(diff)} 차이다."
        )
    return _explanation(inputs, " ".join(parts), contrast, counterfactual)


def _pct(log_ratio: float) -> float:
    return math.exp(log_ratio) - 1


def chain_position(brief: Brief, chain: str) -> dict[str, Any]:
    value = brief.positions[chain]
    inputs = {"chain": chain, "log_ratio": round(value, 4), "goods": len(brief.cards)}
    word = "비싸다" if value > 0 else "싸다"
    text = (
        f"체인 {MIN_CHAINS}곳 이상 가격이 있는 상품 {len(brief.cards)}개에서 {chain} 가격을 "
        f"상품마다 체인 간 중앙값과 비교해 평균하면 시장보다 {abs(_pct(value)):.1%} {word}."
    )
    return _explanation(inputs, text, {"market": 0.0})


def lowest_chain(brief: Brief) -> dict[str, Any]:
    ordered = sorted(brief.positions.items(), key=lambda kv: (kv[1], kv[0]))
    inputs = {"positions": [{"chain": c, "log_ratio": round(v, 4)} for c, v in ordered]}
    first, value = ordered[0]
    parts = [f"상품 전체로 보면 {_ga(first)} 가장 싸다(시장보다 {abs(_pct(value)):.1%} 낮음)."]
    contrast = None
    if len(ordered) > 1:
        second, v2 = ordered[1]
        gap = (_pct(v2) - _pct(value)) * 100
        contrast = {"chain": second, "log_ratio": round(v2, 4), "gap_pp": round(gap, 2)}
        parts.append(f"두 번째 {second}보다 {gap:.1f}%p 낮다.")
    return _explanation(inputs, " ".join(parts), contrast)


def position_shift(brief: Brief, chain: str) -> dict[str, Any]:
    base, now = brief.position_base[chain], brief.positions[chain]
    change = now - base
    inputs = {"chain": chain, "base_date": brief.position_base_date,
              "base": base, "now": now}  # fmt: skip
    word = "비싸졌다" if change > 0 else "싸졌다"
    text = (
        f"{chain}의 시장 대비 위치: {brief.position_base_date} {_pct(base):+.1%} → "
        f"{brief.date} {_pct(now):+.1%}. {abs(change) * 100:.1f}%p {word}. "
        f"기준 {POSITION_SHIFT * 100:.0f}%p보다 {(abs(change) - POSITION_SHIFT) * 100:.1f}%p 크다."
    )
    contrast = {"threshold": POSITION_SHIFT, "margin": round(abs(change) - POSITION_SHIFT, 4)}
    counterfactual = {"text": f"변화가 {POSITION_SHIFT * 100:.0f}%p 밑이었다면 답을 내지 않았다"}
    return _explanation(inputs, text, contrast, counterfactual)


# ---------- 재연: 설명의 inputs로 답의 값을 다시 만든다 ----------


def _min_chains(prices: list[dict]) -> list[str]:
    low = min(p["price"] for p in prices)
    return [p["chain"] for p in prices if p["price"] == low]


def _replay_current(e: dict) -> dict:
    prices = e["inputs"]["prices"]
    return {"chains": _min_chains(prices), "price": min(p["price"] for p in prices)}


def _replay_confirmed(e: dict) -> dict:
    out = _replay_current(e)
    before = set(_min_chains(e["inputs"]["previous_prices"]))
    return {**out, "chains": [c for c in out["chains"] if c in before]}


def _replay_chain_prices(e: dict) -> dict:
    prices = [p["price"] for p in e["inputs"]["prices"]]
    return {"low": min(prices), "high": max(prices), "chains": len(prices)}


def _replay_regular(e: dict) -> dict:
    i = e["inputs"]
    regular = regular_price([(h["price"], h["sale"]) for h in i["history"]])
    return {"regular": regular, "below": round(1 - i["now"] / regular, 4)}


def _replay_unit_price(e: dict) -> dict:
    i = e["inputs"]
    s = i["size"]
    value = unit_price(i["price"], s["total"], s["total_unit"], s["base"], s["base_unit"])
    return {"unit_price": round(value, 2)}


def _replay_rise(e: dict) -> dict:
    i = e["inputs"]
    change = i["now"] / i["before"] - 1
    assert change >= RISE
    return {"before": i["before"], "now": i["now"], "change": round(change, 4)}


def _replay_unit_lowest(e: dict) -> dict:
    goods = e["inputs"]["goods"]
    best = min(g["unit_price"] for g in goods)
    return {"goods": [g["good_id"] for g in goods if g["unit_price"] == best], "of": len(goods)}


def _replay_lowest_chain(e: dict) -> dict:
    positions = e["inputs"]["positions"]
    return {"chain": min(positions, key=lambda p: p["log_ratio"])["chain"]}


def _replay_position_shift(e: dict) -> dict:
    i = e["inputs"]
    change = round(i["now"] - i["base"], 4)
    assert abs(change) >= POSITION_SHIFT
    return {"change": change, "base_date": i["base_date"]}


REPLAY = {
    "current": _replay_current,
    "confirmed": _replay_confirmed,
    "chain_prices": _replay_chain_prices,
    "regular_compare": _replay_regular,
    "unit_price": _replay_unit_price,
    "rise_kept": _replay_rise,
    "price_change": _replay_rise,
    "unit_lowest": _replay_unit_lowest,
    "chain_position": lambda e: {"log_ratio": e["inputs"]["log_ratio"]},
    "lowest_chain": _replay_lowest_chain,
    "position_shift": _replay_position_shift,
}


# ---------- 답하지 않은 이유 ----------


def card_gaps(card: ProductCard, brief: Brief) -> list[str]:
    """카드는 있지만 답하지 않은 인사이트와 이유."""
    gaps = []
    if not card.confirmed:
        before = _names(card.previous_cheapest) or "가격 없음"
        gaps.append(
            f"확인된 최저가 체인: 직전 조사({brief.previous_date})의 최저가({before})와 달라 "
            "'이번 조사' 답만 낸다"
        )
    if card.cheapest_regular is None:
        gaps.append(
            f"평소 가격: 최근 {REGULAR_WINDOW}번 조사 중 세일 표기가 아닌 가격이 "
            f"{REGULAR_MIN}번 미만이다"
        )
    if card.unit_price is None:
        gaps.append("단위가격: 용량 정보가 없거나 단위가 맞지 않는다")
    return gaps


def unanswered(brief: Brief, keywords: list[str], goods: list[str]) -> list[dict[str, Any]]:
    """관심 상품 중 답하지 못한 것과 이유."""
    out = []
    for good, (name, chains) in brief.skipped.items():
        if good in goods or any(k in name for k in keywords):
            reason = (
                "이번 조사에 가격이 없다"
                if chains == 0
                else f"이번 조사에 가격이 있는 체인이 {chains}곳이다. 최저가 체인과 가격 범위는 "
                f"체인 {MIN_CHAINS}곳부터 말한다"
            )
            out.append({"good_id": good, "name": name, "reasons": [reason]})
    for card in brief.cards:
        text = f"{card.name} {card.category or ''}"
        if card.good_id in goods or any(k in text for k in keywords):
            gaps = card_gaps(card, brief)
            if gaps:
                out.append({"good_id": card.good_id, "name": card.name, "reasons": gaps})
    return out
