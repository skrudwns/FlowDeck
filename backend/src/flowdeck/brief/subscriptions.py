"""구독 설정마다 맞춤 브리프 (ADR-0021 2단계).

구독 설정은 "어떤 질문 틀로, 어떤 상품에 대해" 묻는지를 적은 TOML 파일 하나다.

    name = "동네 슈퍼: 라면과 과자"
    purposes = ["sourcing", "substitute", "watch"]
    categories = ["라면", "컵라면"]
    keywords = ["새우깡"]
    goods = ["35"]

- purposes: 질문 틀 키(PURPOSES). "내 가격 점검"(my_price)은 4단계에서 받는다.
- 범위: goods(참가격 goodId), categories(참가격 분류 이름, 정확히 같아야), keywords(상품 이름·분류에
  들어간 말). 셋 다 비우면 모든 상품이다. 하나라도 맞으면 넣는다.

맞춤 브리프는 답 항목(answers.py)만 읽는다. 숫자, 종류, 근거 문구는 전체 브리프와 같은 경로에서
나오고, 여기서는 고르고 늘어놓기만 한다. 실제 사용자의 설정 파일은 공개 저장소에 두지 않는다.
"""

import math
import re
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flowdeck.brief import cost_pressure, explain
from flowdeck.brief.answers import AnswerItem
from flowdeck.brief.cards import Brief
from flowdeck.brief.catalog import (
    CATALOG,
    DATA_SOURCES,
    PURPOSE_SCOPES,
    PURPOSES,
    VARIED_CHAINS,
    per_ten,
    tenths,
)

# 아직 받지 않는 질문 틀과 그 이유
NOT_YET = {"my_price": "사용자 판매가를 받는 4단계에서 한다(ADR-0021)"}
# 상품 단위가 아닌, 체인 전체에 대한 답 항목
CHAIN_ITEMS = ("chain_position", "lowest_chain", "position_shift")
# "왜 이 답인가"에 설명을 붙이는 최대 상품 수. 넘으면 수만 적는다
MAX_WHY = 30
FIELDS = {"name", "purposes", "goods", "categories", "keywords"}


class SubscriptionError(ValueError):
    pass


@dataclass(frozen=True)
class Subscription:
    key: str  # 파일 이름(확장자 뺀 것). 산출물 이름에 쓴다
    name: str
    purposes: tuple[str, ...]
    goods: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()

    @property
    def everything(self) -> bool:
        return not (self.goods or self.categories or self.keywords)

    def wants(self, good: dict[str, Any]) -> bool:
        """상품 하나({good_id, name, category})가 범위에 드나."""
        if self.everything:
            return True
        if good.get("good_id") in self.goods:
            return True
        category = good.get("category") or ""
        if category in self.categories:
            return True
        text = f"{good.get('name', '')} {category}"
        return any(k in text for k in self.keywords)

    def scope_text(self) -> str:
        if self.everything:
            return "모든 상품"
        parts = []
        if self.categories:
            parts.append("분류 " + ", ".join(self.categories))
        if self.keywords:
            parts.append("이름에 " + ", ".join(f"'{k}'" for k in self.keywords))
        if self.goods:
            parts.append(f"상품 번호 {len(self.goods)}개")
        return " 또는 ".join(parts)


def _strings(data: dict, field: str, path: Path) -> tuple[str, ...]:
    value = data.get(field, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise SubscriptionError(f"{path.name}: {field}는 비어 있지 않은 문자열 목록이어야 한다")
    return tuple(v.strip() for v in value)


def load(path: Path) -> Subscription:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = set(data) - FIELDS
    if unknown:
        raise SubscriptionError(f"{path.name}: 모르는 칸 {sorted(unknown)}")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise SubscriptionError(f"{path.name}: name이 없다")
    purposes = _strings(data, "purposes", path)
    if not purposes:
        raise SubscriptionError(f"{path.name}: purposes가 비었다")
    for p in purposes:
        if p in NOT_YET:
            raise SubscriptionError(f"{path.name}: {PURPOSES[p]}는 아직 받지 않는다. {NOT_YET[p]}")
        if p not in PURPOSES:
            raise SubscriptionError(f"{path.name}: 모르는 질문 틀 {p} (가능: {sorted(PURPOSES)})")
    return Subscription(
        key=path.stem, name=name.strip(), purposes=purposes,
        goods=_strings(data, "goods", path), categories=_strings(data, "categories", path),
        keywords=_strings(data, "keywords", path),
    )  # fmt: skip


def load_dir(directory: Path) -> list[Subscription]:
    """디렉터리의 *.toml 전부. 이름순."""
    return [load(p) for p in sorted(directory.glob("*.toml"))]


def _goods_of(item: AnswerItem) -> list[dict[str, Any]]:
    """답 항목이 다루는 상품들. 분류별 단위가격 최저는 1위 상품들."""
    if "good_id" in item.target:
        return [item.target]
    return list(item.value.get("goods", []))


def select(items: list[AnswerItem], sub: Subscription) -> list[AnswerItem]:
    """구독 설정의 질문 틀과 범위에 드는 답 항목.

    - 체인 전체 답 항목(체인 위치 등)은 질문 틀만 맞으면 넣는다. 범위의 상품을 어느 체인에서
      비교할지 판단할 때 같이 보는 맥락이다.
    - 분류별 단위가격 최저는 그 분류가 범위에 들거나, 1위 상품이 범위에 들면 넣는다.
    """
    out = []
    for item in items:
        if item.purpose not in sub.purposes:
            continue
        if item.insight in CHAIN_ITEMS:
            out.append(item)
        elif item.insight == "unit_lowest":
            category = item.target.get("category", "")
            if sub.wants({"category": category}) or any(sub.wants(g) for g in _goods_of(item)):
                out.append(item)
        elif any(sub.wants(g) for g in _goods_of(item)):
            out.append(item)
    return out


def unanswered(brief: Brief, sub: Subscription) -> list[dict[str, Any]]:
    """범위 안 상품 중 답하지 못한 것과 이유. 모든 상품 설정이면 따로 적지 않는다.

    이번 조사에 빠진 상품은 분류를 모르므로 상품 번호와 이름의 검색어로만 맞춘다.
    """
    if sub.everything:
        return []
    categories = {c.good_id: c.category for c in brief.cards}
    words = [*sub.keywords, *sub.categories]
    out = []
    for m in explain.unanswered(brief, words, list(sub.goods)):
        category = categories.get(m["good_id"])
        good = {"good_id": m["good_id"], "name": m["name"], "category": category}
        if sub.wants(good):
            out.append(m)
    return out


# ---------- 맞춤 브리프의 자료 모형 ----------
#
# 마크다운(render)과 대시보드(render_html)가 같은 모형(view)을 읽는다. 모형은 답 항목을 고르고
# 늘어놓을 뿐 새 예측을 만들지 않는다. "한 곳에서 다 살 때"(basket)는 체인 가격 범위 답 항목을
# 더한 관측이다.

# 2위와의 차이가 이보다 작으면 "차이 작음"으로 표시한다 (어디서 사도 거의 같다)
CLOSE_GAP = 0.01
# "한 곳에서 산다면"에 고르는 체인: 구독 상품 중 이 비율 이상에 가격이 있어야 한다
MIN_COVER = 0.7
# 카드의 반올림하지 않은 수 대신 자연 빈도로 말하는 예측 (CATALOG 키)
CHEAPEST = ("confirmed", "current")
# 맞춤 브리프에서 빼는 설명 문장: 가정 문장("X가 N원 내리면 공동 1위가 된다.")과 답 종류를
# 고른 까닭(내부 용어). 앞 공백까지 함께 뺀다
_DROP = re.compile(
    r" ?[^.]*(내리면 공동 1위가 된다|그래서 두 조사 연속이 아니라 '이번 조사' 답이다)\."
)


def _won(x: float) -> str:
    return f"{x:,.0f}원"


def chance(item: AnswerItem) -> dict[str, Any]:
    """답 항목 하나의 '다음 조사에도 맞을 가능성'. 관측이면 None 값."""
    insight = CATALOG[item.insight]
    out: dict[str, Any] = {"text": None, "lo": None, "hi": None, "weak": False}
    if item.downgrade:
        out["text"] = "말하지 않음(실제 성적이 낮아 내림)"
    elif insight.kind == "observation" or insight.observation_only:
        return out
    elif insight.grade == "weak":
        out.update(text="근거 약함", weak=True)
    else:
        out.update(
            text=per_ten(insight.low, insight.high),
            lo=tenths(insight.low), hi=tenths(insight.high),
        )  # fmt: skip
    if item.status.get("delayed"):
        out["text"] += " (자료 지연)"
    return out


def _by_good(items: list[AnswerItem]) -> dict[str, dict[str, AnswerItem]]:
    out: dict[str, dict[str, AnswerItem]] = defaultdict(dict)
    for item in items:
        if "good_id" in item.target and "chain" not in item.target:
            out[item.target["good_id"]][item.insight] = item
    return out


def _cheapest_rows(items: list[AnswerItem]) -> list[dict[str, Any]]:
    rows = []
    for by in _by_good(items).values():
        cheapest = by.get("confirmed") or by.get("current")
        if cheapest is None:
            continue
        contrast = cheapest.explanation.get("contrast") or {}
        spread = by.get("chain_prices")
        regular = by.get("regular_compare")
        below = regular.value["below"] if regular else None
        rows.append({
            "good_id": cheapest.target["good_id"],
            "name": cheapest.target["name"],
            "category": cheapest.target.get("category") or "",
            "chains": list(cheapest.value["chains"]),
            "price": cheapest.value["price"],
            "sale": bool(cheapest.value.get("sale")),
            "insight": cheapest.insight,
            "changed": cheapest.insight == "current",
            "chance": chance(cheapest),
            "runner": contrast.get("chain"),
            "gap": contrast.get("diff"),
            "gap_ratio": contrast.get("ratio"),
            "close": contrast.get("ratio") is not None and contrast["ratio"] < CLOSE_GAP,
            "chain_count": spread.value["chains"] if spread else None,
            "low": spread.value["low"] if spread else None,
            "high": spread.value["high"] if spread else None,
            "regular_below": below,
            "why": _DROP.sub("", cheapest.explanation.get("text") or "").strip(),
        })  # fmt: skip
    return sorted(rows, key=lambda r: (r["category"], r["name"]))


def basket(items: list[AnswerItem]) -> dict[str, Any] | None:
    """구독 상품을 체인 한 곳에서 다 살 때 상품마다 가장 싼 곳보다 얼마나 더 드나 (관측)."""
    prices = {
        i.target["good_id"]: i.value["prices"]
        for i in items
        if i.insight == "chain_prices" and i.value.get("prices")
    }
    if len(prices) < 3:
        return None
    chains = sorted({c for p in prices.values() for c in p})
    rows = []
    for chain in chains:
        carried = [g for g, p in prices.items() if chain in p]
        total = sum(prices[g][chain] for g in carried)
        best = sum(min(prices[g].values()) for g in carried)
        rows.append({
            "chain": chain, "goods": len(carried), "cover": len(carried) / len(prices),
            "total": total, "best": best, "extra": total - best, "ratio": total / best - 1,
        })  # fmt: skip
    rows.sort(key=lambda r: (r["ratio"], -r["goods"]))
    eligible = [r for r in rows if r["cover"] >= MIN_COVER]
    return {"of": len(prices), "rows": rows, "pick": eligible[0] if eligible else None}


def costs_for(brief: Brief, sub: Subscription, costs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """이 구독 설정과 이어지는 원가 압력 품목. 범위에 드는 이번 조사 상품의 분류로 맞춘다.

    오른 가격이 없어도 원가 압력은 따로 보이므로, 답 항목이 아니라 상품 목록(brief.cards)을 본다.
    """
    if "watch" not in sub.purposes:
        return []
    categories = {
        c.category or ""
        for c in brief.cards
        if sub.wants({"good_id": c.good_id, "name": c.name, "category": c.category})
    }
    return cost_pressure.relevant(costs, categories, sub.everything)


def _costs(costs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """원가 압력 품목(AN-0013 S5)에 가능성을 붙인다. 켜진 신호에만."""
    insight = CATALOG["cost_pressure"]
    out = []
    for c in costs:
        chance = {"text": None, "lo": None, "hi": None, "weak": False}
        if c["active"]:
            chance.update(
                text=per_ten(insight.low, insight.high),
                lo=tenths(insight.low), hi=tenths(insight.high),
            )  # fmt: skip
        out.append({**c, "chance": chance})
    return out


def view(
    sub: Subscription,
    items: list[AnswerItem],
    date: str,
    unanswered: list[dict[str, Any]] | None = None,
    delayed: str | None = None,
    provenance: str | None = None,
    costs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """맞춤 브리프 하나의 자료 모형. items는 select를 거친 답 항목.

    costs: costs_for로 고른 원가 압력 품목. 가격 변동 감시를 보는 설정에서만 쓴다.
    """
    sourcing = [i for i in items if i.purpose == "sourcing"]
    rows = _cheapest_rows(sourcing)
    goods = {g["good_id"] for i in items for g in _goods_of(i) if "good_id" in g}
    timeliness = next((i.status["timeliness"] for i in items if i.status.get("timeliness")), None)
    positions = sorted(
        (
            {"chain": i.target["chain"], "ratio": math.exp(i.value["log_ratio"]) - 1}
            for i in sourcing
            if i.insight == "chain_position"
        ),
        key=lambda r: r["ratio"],
    )
    rises = sorted(
        (
            {
                "name": i.target["name"],
                "chain": i.target["chain"],
                "before": i.value["before"],
                "now": i.value["now"],
                "change": i.value["change"],
                "chance": chance(i),
            }  # fmt: skip
            for i in items
            if i.purpose == "watch" and i.insight in ("rise_kept", "price_change")
        ),
        key=lambda r: -r["change"],
    )
    substitutes = [
        {
            "category": i.target["category"],
            "unit": i.target["unit"],
            "names": [g["name"] for g in i.value["goods"]],
            "unit_price": i.value["unit_price"],
            "of": i.value["of"],
            "chance": chance(i),
        }  # fmt: skip
        for i in items
        if i.purpose == "substitute" and i.insight == "unit_lowest"
    ]
    # 확인된 최저가를 못 낸 이유가 '직전 조사와 달라서'이면 이번 조사 답이 있으니 빼고,
    # 그 상품은 "가장 싼 곳이 바뀐 상품"에서 보인다
    answered = {r["good_id"] for r in rows}
    confirmed_prefix = f"{CATALOG['confirmed'].name}:"
    missing = []
    for m in unanswered or []:
        reasons = [
            r for r in m["reasons"]
            if not (m["good_id"] in answered and r.startswith(confirmed_prefix))
        ]  # fmt: skip
        if reasons:
            missing.append({**m, "reasons": reasons})
    used: dict[str, AnswerItem] = {}
    for item in items:
        used.setdefault(item.insight, item)
    predictions, observations = [], []
    for key, item in used.items():
        insight = CATALOG[key]
        if insight.kind == "observation" or insight.observation_only:
            observations.append(insight.name)
            continue
        text = item.downgrade or insight.evidence()
        if item.status.get("delayed") and not item.downgrade:
            text = f"자료 지연(마지막 조사일 {item.status['timeliness']['age_days']}일 전). " + text
        predictions.append({"name": insight.name, "label": item.kind, "text": text})
    b = basket(sourcing) if "sourcing" in sub.purposes else None
    if b:
        observations.append(CATALOG["basket"].name)
    pressures = _costs(costs or []) if "watch" in sub.purposes else []
    if any(c["active"] for c in pressures):
        insight = CATALOG["cost_pressure"]
        predictions.append(
            {"name": insight.name, "label": insight.label, "text": insight.evidence()}
        )
    if pressures:
        observations.append(CATALOG["cost_change"].name)
    lowest = next((i for i in sourcing if i.insight == "lowest_chain"), None)
    named = {c for i in sourcing if i.insight in (*CHEAPEST, *CHAIN_ITEMS) for c in i.chains}
    return {
        "title": sub.name,
        "date": date,
        "purposes": [PURPOSES[p] for p in sub.purposes],
        "scope": sub.scope_text(),
        "goods": len(goods),
        "timeliness": timeliness,
        "delayed": delayed,
        "sourcing": "sourcing" in sub.purposes,
        "scope_note": PURPOSE_SCOPES.get("sourcing") if "sourcing" in sub.purposes else None,
        "rows": rows,
        "basket": b,
        "positions": positions,
        "lowest_chain": lowest.explanation.get("text") if lowest else None,
        "watch": "watch" in sub.purposes,
        "rises": rises,
        "costs": pressures,
        "cost_source": DATA_SOURCES["ecos"] if pressures else None,
        "substitute": "substitute" in sub.purposes,
        "substitutes": substitutes,
        "unanswered": missing,
        "predictions": predictions,
        "observations": observations,
        "varied": [c for c in VARIED_CHAINS if c in named],
        "provenance": provenance,
    }


def headline(v: dict[str, Any]) -> list[str]:
    """맨 위 '한눈에' 줄들. 숫자는 모형에 있는 것만 쓴다."""
    lines = []
    t = v["timeliness"]
    if t:
        text = f"{v['date']} 조사 자료다(오늘까지 {t['age_days']}일)."
        if t.get("overdue"):
            text += f" 다음 조사 예상일({t['next_expected']})이 지났는데 새 자료가 아직 없다."
        lines.append(text)
    b = v["basket"]
    if b and b["pick"]:
        pick, worst = b["pick"], b["rows"][-1]
        text = (
            f"한 곳에서 다 산다면 {pick['chain']}: 가격이 있는 {pick['goods']}개를 상품마다 가장 싼"
            f" 곳에서 산 것보다 {pick['ratio']:.1%}({_won(pick['extra'])}) 더 든다."
        )
        if worst["chain"] != pick["chain"]:
            text += f" 가장 많이 더 드는 곳은 {worst['chain']}({worst['ratio']:.1%})."
        lines.append(text)
    rows = v["rows"]
    if rows:
        kept = [r for r in rows if not r["changed"]]
        changed = [r for r in rows if r["changed"]]
        text = f"상품 {len(rows)}개 중 {len(kept)}개는 두 조사 연속 같은 곳이 가장 쌌다"
        if kept and kept[0]["chance"]["text"]:
            text += f"(다음 조사에도 가장 쌀 가능성 {kept[0]['chance']['text']})"
        text += "."
        if changed:
            text += f" {len(changed)}개는 이번에 가장 싼 곳이 바뀌었다."
        close = sum(r["close"] for r in rows)
        if close:
            text += f" {close}개는 2위와 1% 미만 차이라 어디서 사도 거의 같다."
        lines.append(text)
    if v["watch"]:
        if v["rises"]:
            top = v["rises"][0]
            lines.append(
                f"직전 조사보다 5% 넘게 오른 가격 {len(v['rises'])}건. 가장 크게 오른 것은"
                f" {top['name']}({top['chain']} {top['change']:+.1%})."
            )
        else:
            lines.append("직전 조사보다 5% 넘게 오른 가격은 없다.")
        line = cost_headline(v["costs"])
        if line:
            lines.append(line)
    if v["substitute"] and v["substitutes"]:
        lines.append(
            f"같은 분류에서 단위가격이 가장 싼 상품을 {len(v['substitutes'])}개 분류에서 골랐다."
        )
    return lines


def _items_text(c: dict[str, Any]) -> str:
    return "·".join(c["items"])


def cost_label(c: dict[str, Any]) -> str:
    """수입물가 품목 이름과 원료. 같으면 한 번만 ("원당")."""
    return c["name"] if c["material"] == c["name"] else f"{c['name']}({c['material']})"


def cost_headline(costs: list[dict[str, Any]]) -> str | None:
    """원가 압력 한 줄. 켜진 신호가 있으면 그것을, 없으면 6개월 변화가 기준 아래라는 것을."""
    if not costs:
        return None
    on = [c for c in costs if c["active"]]
    if on:
        c = on[0]
        text = (
            f"원가 압력: {cost_label(c)} 수입물가가 {c['start']}까지 6개월 새"
            f" {c['start_change']:+.0%} 올랐다. 이런 뒤 12개월 안에 {_items_text(c)} 물가가 전체"
            f" 물가보다 더 오른 경우가 {c['chance']['text']}({c['until']}까지 본다)."
        )
        if c["change"] is not None and c["last"] != c["start"]:
            text += f" 마지막 자료 달({c['last']})의 6개월 변화는 {c['change']:+.0%}다."
        if len(on) > 1:
            text += " 그 밖에 " + ", ".join(o["name"] for o in on[1:]) + "도 신호가 켜졌다."
        return text
    changes = ", ".join(f"{c['name']} {c['change']:+.0%}" for c in costs if c["change"] is not None)
    return (
        f"구독 상품의 원료 수입물가 6개월 변화({costs[0]['last']} 기준: {changes})는"
        " 원가 압력 기준 15%보다 작다."
    )


# ---------- 마크다운 ----------


def _gap_text(r: dict[str, Any]) -> str:
    if r["gap"] is None:
        return "-"
    text = f"{_won(r['gap'])}({r['gap_ratio']:.1%})"
    return text + ", 차이 작음" if r["close"] else text


def _regular_text(below: float | None) -> str:
    if below is None:
        return "-"
    if abs(below) < 0.005:
        return "같음"
    return f"{abs(below):.0%} {'낮음' if below > 0 else '높음'}"


def render(
    sub: Subscription,
    items: list[AnswerItem],
    date: str,
    unanswered: list[dict[str, Any]] | None = None,
    delayed: str | None = None,
    provenance: str | None = None,
    costs: list[dict[str, Any]] | None = None,
) -> str:
    """구독 설정 하나의 맞춤 브리프 (마크다운). items는 select를 거친 답 항목."""
    v = view(sub, items, date, unanswered, delayed, provenance, costs)
    lines = [f"# {v['title']}: {date} 조사 가격 브리프", ""]
    if delayed:
        lines += [f"**{delayed}.**", ""]
    lines += [
        f"- 보는 것: {', '.join(v['purposes'])}",
        f"- 상품: {v['scope']} → 이번 조사에 가격이 있는 상품 {v['goods']}개",
        "- '가능성'은 지난 자료로 되짚어 본 적중률이다. 나머지 숫자는 조사일의 값이다.",
        "",
    ]
    if not items and not v["costs"]:
        lines += ["고른 상품과 보는 것에 맞는 답이 이번 조사에는 없다.", ""]
        if provenance:
            lines += [f"출처: {provenance}", ""]
        return "\n".join(lines)
    lines += ["## 한눈에", "", *[f"- {h}" for h in headline(v)], ""]

    if v["sourcing"]:
        lines += ["## 대형 체인 소매가 비교", "", f"{v['scope_note']}.", ""]
        b = v["basket"]
        if b:
            lines += [
                f"한 곳에서 다 살 때 (구독 상품 {b['of']}개 중 그 체인에 가격이 있는 것만):",
                "",
                "| 체인 | 가격이 있는 상품 | 합계 | 상품마다 가장 싼 곳 | 더 드는 돈 |",
                "|---|---|---|---|---|",
                *[
                    f"| {r['chain']} | {r['goods']}개 | {_won(r['total'])} | {_won(r['best'])} "
                    f"| {_won(r['extra'])} ({r['ratio']:+.1%}) |"
                    for r in b["rows"]
                ],
                "",
            ]
        if v["rows"]:
            lines += [
                "| 상품 | 가장 싼 곳 | 가격 | 2위보다 싼 만큼 | 다음 조사에도 가장 쌀 가능성 "
                "| 그곳 평소 가격보다 |",
                "|---|---|---|---|---|---|",
            ]
            for r in v["rows"]:
                sale = " (세일 표기)" if r["sale"] else ""
                mark = " (이번에 바뀜)" if r["changed"] else ""
                lines.append(
                    f"| {r['name']} | {', '.join(r['chains'])}{mark} | {_won(r['price'])}{sale} "
                    f"| {_gap_text(r)} | {r['chance']['text'] or '-'} "
                    f"| {_regular_text(r['regular_below'])} |"
                )
            lines.append("")
        if v["positions"]:
            lines += [
                "체인 위치 (구독 상품이 아니라 조사한 모든 상품에서,"
                " 상품마다 체인 간 중앙값과 비교):",
                "",
                "| 체인 | 시장 중앙값보다 |",
                "|---|---|",
                *[
                    f"| {p['chain']} | {abs(p['ratio']):.1%} {'쌈' if p['ratio'] < 0 else '비쌈'} |"
                    for p in v["positions"]
                ],
                "",
            ]
        if v["varied"]:
            lines += [f"{'·'.join(v['varied'])} 가격은 점포마다 달라 조사한 점포 기준이다.", ""]
        changed = [r for r in v["rows"] if r["changed"]]
        if changed:
            lines += ["### 가장 싼 곳이 바뀐 상품", ""]
            lines += [f"- **{r['name']}**: {r['why']}" for r in changed[:MAX_WHY]]
            lines.append("")

    if v["substitute"]:
        lines += ["## 대체 상품", ""]
        if v["substitutes"]:
            lines += [
                "| 분류 (기준량) | 단위가격이 가장 싼 상품 | 단위가격 | 비교한 상품 "
                "| 다음 조사에도 가장 쌀 가능성 |",
                "|---|---|---|---|---|",
                *[
                    f"| {s['category']} ({s['unit']}) | {', '.join(s['names'])} "
                    f"| {s['unit_price']:,.1f}원 | {s['of']}개 | {s['chance']['text'] or '-'} |"
                    for s in v["substitutes"]
                ],
                "",
            ]
        else:
            lines += ["고른 상품에 단위가격을 비교할 분류(같은 기준량 상품 3개 이상)가 없다.", ""]

    if v["watch"]:
        lines += ["## 가격 변동 감시", ""]
        if v["rises"]:
            lines += [
                "| 상품 | 체인 | 직전 조사 | 이번 조사 | 변화 | 오른 값이 유지될 가능성 |",
                "|---|---|---|---|---|---|",
                *[
                    f"| {r['name']} | {r['chain']} | {_won(r['before'])} | {_won(r['now'])} "
                    f"| {r['change']:+.1%} | {r['chance']['text'] or '말하지 않음'} |"
                    for r in v["rises"]
                ],
                "",
            ]
        else:
            lines += ["고른 상품에서 직전 조사보다 5% 넘게 오른 가격이 없다.", ""]
        if v["costs"]:
            lines += [
                "### 원가 압력 (수입물가 → 소비자물가 품목)",
                "",
                "원료의 수입물가(원화기준)가 6개월 새 15% 넘게 오르면 신호가 켜진다."
                " 가능성은 그 뒤 12개월 안에 짝지은 품목의 물가가 전체 물가보다 3% 넘게 더"
                " 오른 비율이다. 품목군 평균이라 상품 하나의 가격을 말하지 않는다.",
                "",
                "| 원료 (수입물가) | 6개월 변화 | 신호 | 짝지은 소비자물가 품목 "
                "| 12개월 안에 더 오를 가능성 |",
                "|---|---|---|---|---|",
            ]
            for c in v["costs"]:
                change = f"{c['change']:+.1%}" if c["change"] is not None else "-"
                signal = (
                    f"켜짐 ({c['start']}에 6개월 {c['start_change']:+.1%}, {c['until']}까지)"
                    if c["active"]
                    else "꺼짐"
                )
                lines.append(
                    f"| {cost_label(c)} | {change} ({c['last']}) | {signal} "
                    f"| {_items_text(c)} | {c['chance']['text'] or '-'} |"
                )
            lines.append("")

    if v["unanswered"]:
        lines += ["## 답하지 못한 것", ""]
        lines += [f"- **{m['name']}**: " + "; ".join(m["reasons"]) for m in v["unanswered"]]
        lines.append("")
    lines += ["## 숫자의 근거", ""]
    lines += [f"- **{p['name']}** ({p['label']}): {p['text']}." for p in v["predictions"]]
    if v["observations"]:
        lines.append(
            f"- 관측(조사일의 값, 앞으로를 말하지 않는다): {', '.join(v['observations'])}."
        )
    lines.append("")
    if provenance:
        lines += [f"출처: {provenance}", ""]
    if v["cost_source"]:
        lines += [f"원가 출처: {v['cost_source']}", ""]
    return "\n".join(lines)
