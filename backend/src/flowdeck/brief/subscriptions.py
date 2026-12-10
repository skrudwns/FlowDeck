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

import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flowdeck.brief import explain
from flowdeck.brief.answers import AnswerItem
from flowdeck.brief.cards import Brief
from flowdeck.brief.catalog import CATALOG, PURPOSE_SCOPES, PURPOSES, VARIED_CHAINS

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


# ---------- 맞춤 브리프 ----------


def _won(x: float) -> str:
    return f"{x:,.0f}원"


def _by_good(items: list[AnswerItem]) -> dict[str, dict[str, AnswerItem]]:
    out: dict[str, dict[str, AnswerItem]] = defaultdict(dict)
    for item in items:
        if "good_id" in item.target and "chain" not in item.target:
            out[item.target["good_id"]][item.insight] = item
    return out


def _sourcing(items: list[AnswerItem]) -> list[str]:
    goods = _by_good(items)
    lines = []
    rows = []
    for by in sorted(goods.values(), key=_name):
        cheapest = by.get("confirmed") or by.get("current")
        if cheapest is None:
            continue
        value = cheapest.value
        label = "확인됨" if cheapest.insight == "confirmed" else "이번 조사"
        sale = " (세일 표기)" if value.get("sale") else ""
        spread = by.get("chain_prices")
        spread_text = (
            f"{_won(spread.value['low'])} ~ {_won(spread.value['high'])} "
            f"({spread.value['chains']}곳)"
            if spread
            else "-"
        )
        regular = by.get("regular_compare")
        regular_text = "-"
        if regular:
            below = regular.value["below"]
            word = "낮음" if below > 0 else "높음"
            regular_text = "같음" if abs(below) < 0.005 else f"{abs(below):.0%} {word}"
        rows.append(
            f"| {_name(by)} | {', '.join(value['chains'])} ({label}) "
            f"| {_won(value['price'])}{sale} | {spread_text} | {regular_text} | {cheapest.kind} |"
        )
    if rows:
        lines += [
            "| 상품 | 가장 싼 체인 | 가격 | 체인 가격 범위 | 그 체인 평소 가격보다 | 종류 |",
            "|---|---|---|---|---|---|",
            *rows,
            "",
            *_varied_note([i for i in items if i.insight in ("confirmed", "current")]),
        ]
    chain_items = [i for i in items if i.insight in CHAIN_ITEMS]
    if chain_items:
        lines += ["체인 전체(범위의 상품이 아니라 조사한 모든 상품 기준):", ""]
        lines += [f"- {i.explanation.get('text') or CATALOG[i.insight].name}" for i in chain_items]
        lines += ["", *_varied_note(chain_items)]
    return lines


def _substitute(items: list[AnswerItem]) -> list[str]:
    rows = []
    for item in items:
        if item.insight != "unit_lowest":
            continue
        names = ", ".join(g["name"] for g in item.value["goods"])
        rows.append(
            f"| {item.target['category']} ({item.target['unit']}) | {names} "
            f"| {item.value['unit_price']:,.1f}원 | {item.value['of']}개 | {item.kind} |"
        )
    if not rows:
        return ["범위 안에 단위가격을 비교할 분류(같은 기준량 상품 3개 이상)가 없다.", ""]
    return [
        "| 분류 (기준량) | 단위가격 최저 | 단위가격 | 비교한 상품 | 종류 |",
        "|---|---|---|---|---|",
        *rows,
        "",
    ]


def _watch(items: list[AnswerItem]) -> list[str]:
    rows = []
    for item in items:
        if item.insight not in ("rise_kept", "price_change"):
            continue
        v = item.value
        rows.append(
            f"| {item.target['name']} | {item.target['chain']} | {_won(v['before'])} "
            f"| {_won(v['now'])} | {v['change']:+.1%} | {item.kind} |"
        )
    if not rows:
        return ["범위 안에서 이전 조사보다 크게 오른 가격이 없다.", ""]
    return [
        "| 상품 | 체인 | 이전 조사 | 이번 조사 | 변화 | 종류 |",
        "|---|---|---|---|---|---|",
        *rows,
        "",
    ]


def _name(by: dict[str, AnswerItem]) -> str:
    return next(iter(by.values())).target.get("name", "")


SECTIONS = {"sourcing": _sourcing, "substitute": _substitute, "watch": _watch}


def _evidence_lines(items: list[AnswerItem]) -> list[str]:
    """쓴 인사이트마다 근거 한 줄. 같은 인사이트는 한 번만."""
    seen: dict[str, AnswerItem] = {}
    for item in items:
        seen.setdefault(item.insight, item)
    lines = []
    for key, item in seen.items():
        # 상품·체인마다 붙는 말(조사한 점포 기준)은 빼고 인사이트 한 줄만
        text = item.downgrade or CATALOG[key].evidence()
        if item.status.get("delayed") and not item.downgrade:
            text = f"자료 지연(마지막 조사일 {item.status['timeliness']['age_days']}일 전). " + text
        lines.append(f"- **{CATALOG[key].name}** ({item.kind}): {text}.")
    return lines


def _varied_note(items: list[AnswerItem]) -> list[str]:
    named = {c for i in items for c in i.chains}
    varied = [c for c in VARIED_CHAINS if c in named]
    if not varied:
        return []
    return [f"{'·'.join(varied)} 가격은 점포마다 달라 조사한 점포 기준이다.", ""]


def render(
    sub: Subscription,
    items: list[AnswerItem],
    date: str,
    unanswered: list[dict[str, Any]] | None = None,
    delayed: str | None = None,
    provenance: str | None = None,
) -> str:
    """구독 설정 하나의 맞춤 브리프 (마크다운). items는 select를 거친 답 항목."""
    goods = {g["good_id"] for i in items for g in _goods_of(i) if "good_id" in g}
    lines = [f"# {sub.name}: {date} 조사 맞춤 브리프", ""]
    if delayed:
        lines += [f"**{delayed}.**", ""]
    lines += [
        f"- 질문 틀: {', '.join(PURPOSES[p] for p in sub.purposes)}",
        f"- 범위: {sub.scope_text()} → 이번 조사에 답한 상품 {len(goods)}개",
        "- 숫자와 근거는 전체 브리프와 같은 계산에서 나온다. 관측은 조사일의 값이고, 예측만"
        " 다음 조사에도 맞을지 말한다.",
        "",
    ]
    for purpose in sub.purposes:
        lines += [f"## {PURPOSES[purpose]}", ""]
        if purpose in PURPOSE_SCOPES:
            lines += [f"{PURPOSE_SCOPES[purpose]}.", ""]
        lines += SECTIONS[purpose]([i for i in items if i.purpose == purpose])

    why = [i for i in items if i.insight in ("confirmed", "current") and i.explanation.get("text")]
    if why:
        lines += ["## 왜 이 답인가", ""]
        for item in why[:MAX_WHY]:
            lines.append(f"- **{item.target['name']}**: {item.explanation['text']}")
        if len(why) > MAX_WHY:
            lines.append(f"- 그 밖에 {len(why) - MAX_WHY}개 상품은 답 항목 JSON의 설명에 있다.")
        lines.append("")
    if unanswered:
        lines += ["## 답하지 못한 것", ""]
        lines += [f"- **{m['name']}**: " + "; ".join(m["reasons"]) for m in unanswered]
        lines.append("")
    if items:
        lines += ["## 근거", "", *_evidence_lines(items), ""]
    else:
        lines += ["범위와 질문 틀에 맞는 답이 이번 조사에는 없다.", ""]
    if provenance:
        lines += [f"출처: {provenance}", ""]
    return "\n".join(lines)
