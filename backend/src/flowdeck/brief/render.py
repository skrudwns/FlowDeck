"""브리프를 마크다운과 CSV로."""

import csv
import io
import math

from flowdeck.brief import explain
from flowdeck.brief.cards import (
    MIN_CHAINS,
    POSITION_LOOKBACK,
    POSITION_SHIFT,
    RISE_CHAINS,
    Brief,
    ProductCard,
)
from flowdeck.brief.catalog import CATALOG
from flowdeck.brief.data_status import (
    DataContext,
    brief_status,
    clarity,
    comparability,
    delayed_note,
)
from flowdeck.brief.track_record import (
    DOWNGRADED,
    MIN_DATES,
    WATCH,
    LiveRecord,
    downgrade_text,
    paired_text,
)
from flowdeck.chamgagyeok.derive import REGULAR_WINDOW

TOP = 20


def _won(price: float) -> str:
    return f"{price:,.0f}원"


def _gap(gap: float) -> str:
    return "1% 미만 낮음" if gap < 0.005 else f"{gap:.0%} 낮음"


def _chains(names: tuple[str, ...]) -> str:
    return "·".join(names)


def _matches(card: ProductCard, keywords: list[str], goods: list[str]) -> bool:
    if card.good_id in goods:
        return True
    text = f"{card.name} {card.category or ''}"
    return any(k in text for k in keywords)


def _unit(c: ProductCard) -> str:
    if c.unit_price is None or c.unit_label is None:
        return "-"
    return f"{c.unit_label} {c.unit_price:,.0f}원"


def _regular(c: ProductCard) -> str:
    regular, below = c.cheapest_regular, c.below_regular
    if regular is None or below is None:
        return "-"
    if abs(below) < 0.005:
        return "평소와 같음"
    word = "낮음" if below > 0 else "높음"
    return f"평소 {_won(regular)}보다 {abs(below):.0%} {word}"


def _product_table(cards: list[ProductCard]) -> list[str]:
    lines = [
        "| 상품 | 가장 싼 체인 | 가격 | 단위가격 | 그 체인 평소 가격과 비교 "
        "| 체인 가격 범위 | 나머지 체인 중앙값보다 |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in cards:
        mark = "확인됨" if c.confirmed else "이번 조사"
        chains = _chains(c.confirmed or c.cheapest)
        sale = " (세일 표기)" if any(c.sale.get(x) == "Y" for x in c.cheapest) else ""
        lines.append(
            f"| {c.name} | {chains} ({mark}) | {_won(c.low)}{sale} | {_unit(c)} | {_regular(c)} "
            f"| {_won(c.low)} ~ {_won(c.high)} ({len(c.prices)}곳) | {_gap(c.gap)} |"
        )
    return lines


def _unit_ranking(brief: Brief, picked: list[ProductCard], top: int = 5) -> list[str]:
    """관심 상품과 같은 분류·같은 기준량의 상품을 단위가격 순으로."""
    groups = sorted({(c.category, c.unit_label) for c in picked if c.category and c.unit_label})
    lines: list[str] = []
    for category, label in groups:
        same = sorted(
            (
                c
                for c in brief.cards
                if c.category == category and c.unit_label == label and c.unit_price is not None
            ),
            key=lambda c: c.unit_price,
        )
        if len(same) < 2:
            continue
        lines += [
            "",
            f"### {category} ({label}, {len(same)}개 중 {min(top, len(same))}개)",
            "",
            f"1위: {CATALOG['unit_lowest'].evidence()}."
            if len(same) >= MIN_CHAINS
            else "상품이 2개뿐이라 1위가 유지되는지는 검증하지 않았다(AN-0009는 3개 이상만 봤다).",
            "",
            "| 순위 | 상품 | 가장 싼 체인 | 가격 | 단위가격 |",
            "|---|---|---|---|---|",
        ]
        for i, c in enumerate(same[:top], 1):
            lines.append(f"| {i} | {c.name} | {_chains(c.cheapest)} | {_won(c.low)} | {_unit(c)} |")
    return lines


def _pct(log_ratio: float) -> str:
    value = math.exp(log_ratio) - 1
    return "같음" if abs(value) < 0.0005 else f"{value:+.1%}"


def _position_section(brief: Brief) -> list[str]:
    """체인 위치: 시장 중앙값 대비 (AN-0009). 수치는 관측값, 최저가 체인과 큰 변화에만 적중률."""
    if not brief.positions:
        return []
    base = brief.position_base_date
    head = (
        f"| 체인 | 시장 중앙값 대비 | {base} 조사보다 |" if base else "| 체인 | 시장 중앙값 대비 |"
    )
    lines = ["", "## 체인 위치", "", head, "|---|---|---|" if base else "|---|---|"]
    moved = []
    for chain, value in sorted(brief.positions.items(), key=lambda kv: kv[1]):
        row = f"| {chain} | {_pct(value)} |"
        if base:
            delta = brief.position_change.get(chain)
            if delta is None:
                row += " - |"
            else:
                row += f" {delta * 100:+.1f}%p |"
                if abs(delta) >= POSITION_SHIFT:
                    moved.append((chain, delta))
        lines.append(row)
    lowest = brief.lowest_chain
    lines += [
        "",
        f"- 상품 전체로 가장 싼 체인은 **{lowest}**. {CATALOG['lowest_chain'].evidence()}.",
    ]
    for chain, delta in moved:
        word = "비싸졌다" if delta > 0 else "싸졌다"
        lines.append(
            f"- **{chain}**는 {POSITION_LOOKBACK}번 전 조사보다 시장 대비 {abs(delta) * 100:.1f}%p "
            f"{word}. 이만큼 움직인 변화가 다음 조사에도 같은 방향이었나: "
            f"{CATALOG['position_shift'].evidence()}."
        )
    lines.append(
        "- 위치 수치 자체는 2주 사이 ±2%p 밖으로 나가는 일이 23%라 수치는 관측값으로만 본다."
    )
    return lines


def _rise_section(brief: Brief) -> list[str]:
    if not brief.rises:
        return []
    rises = sorted(brief.rises, key=lambda r: r.change, reverse=True)
    lines = [
        "",
        f"## {'·'.join(RISE_CHAINS)}에서 5% 이상 오른 상품 ({len(rises)}개 중 "
        f"{min(len(rises), TOP)}개)",
        "",
        f"다음 조사에도 인상이 유지되나: {CATALOG['rise_kept'].evidence()}.",
        "",
        "| 상품 | 체인 | 이전 | 이번 | 오름 |",
        "|---|---|---|---|---|",
    ]
    for r in rises[:TOP]:
        lines.append(
            f"| {r.card.name} | {r.chain} | {_won(r.before)} | {_won(r.now)} | {r.change:.0%} |"
        )
    return lines


KIND_NAMES = {"confirmed": "확인됨", "current": "이번 조사"}


def _actual(r: LiveRecord) -> str:
    if r.interval is not None:
        lo, hi = r.interval
        return f"{r.rate:.1%} (95% 구간 {lo:.0%}~{hi:.0%})"
    days = ", ".join(f"{d.rate:.0%}" for d in r.dates)
    return f"조사일별 {days} (조사일 {MIN_DATES}개 전이라 아직 판단 이름)"


def _live_section(live: list[LiveRecord] | None) -> list[str]:
    """실제로 내보낸 카드를 다음 조사일로 채점한 결과와 감시 (ADR-0020, ADR-0025 5절)."""
    if live is None:
        return []
    lines = ["## 지난 브리프는 맞았나", ""]
    if not any(r.judged for r in live):
        lines += ["아직 채점한 브리프가 없다. 다음 조사일 자료가 들어오면 채점한다.", ""]
        return lines
    lines += [
        "지난 브리프의 카드를 다음 조사일 가격으로 채점했다.",
        "",
        "| 카드 | 채점한 브리프 | 맞음 | 실제 적중률 | 말한 적중률 | 감시 |",
        "|---|---|---|---|---|---|",
    ]
    for r in live:
        info = CATALOG[r.kind]
        if not r.judged:
            lines.append(f"| {KIND_NAMES[r.kind]} | 0회 | - | - | {info.rate:.1%} | 채점 전 |")
            continue
        lo, hi = r.sequence
        lines.append(
            f"| {KIND_NAMES[r.kind]} | {r.briefs}회 | {r.hits:,}/{r.judged:,} | {_actual(r)} "
            f"| {info.rate:.1%} | {r.status} (신뢰 수열 {lo:.0%}~{hi:.0%}) |"
        )
    lines += [
        "",
        "- 감시: 조사일마다 적중률을 하나로 보고 95% 신뢰 수열을 낸다. 몇 번을 들여다봐도 잘못 울릴"
        " 확률이 5%를 넘지 않는다. 상한이 되짚어 본 적중률보다 낮으면 주의, 기준선보다 낮으면"
        " 카드를 자동으로 강등해 적중률을 쓰지 않는다. 같은 카드에 단순 규칙을 썼을 때와의 차이도"
        " 감시한다. 되돌리는 것은 사람이 한다.",
    ]
    for r in live:
        paired = paired_text(r)
        if paired:
            lines.append(f"- {KIND_NAMES[r.kind]}: {paired}.")
    briers = [r for r in live if r.brier is not None]
    if briers:
        parts = [
            f"{KIND_NAMES[r.kind]} {r.brier:.3f} (기준선 비율로 말했다면 {r.brier_baseline:.3f}, "
            f"기술 점수 {r.skill:+.2f})"
            for r in briers
        ]
        lines.append(
            "- Brier 점수(낮을수록 좋음): " + ", ".join(parts) + ". 카드마다 말한 비율이 하나라"
            " 말한 비율이 실제와 얼마나 가까운지만 잰다."
        )
    for r in live:
        if r.status == DOWNGRADED:
            lines += ["", f"**강등**: {KIND_NAMES[r.kind]} 카드. {r.reason}. 적중률을 쓰지 않는다."]
        elif r.status == WATCH:
            lines += ["", f"**주의**: {KIND_NAMES[r.kind]} 카드. {r.reason}."]
    lines.append("")
    return lines


def _evidence(key: str, live: list[LiveRecord] | None, status: dict | None = None) -> str:
    record = next((r for r in live or [] if r.kind == key), None)
    if record is not None and record.downgraded:
        return downgrade_text(record)
    text = CATALOG[key].evidence()
    if status and status["timeliness"]["stale"]:
        text = f"자료 지연(마지막 조사일 {status['timeliness']['age_days']}일 전). " + text
    return text


def _status_section(status: dict | None) -> list[str]:
    """자료 상태 (ADR-0025 6절)."""
    if status is None:
        return []
    lines = []
    if status["timeliness"]["stale"]:
        lines += [f"**{delayed_note(status)}.**", ""]
    lines += [
        "## 자료 상태",
        "",
        f"- 시의성: {status['timeliness']['text']}.",
        f"- 정확성: {status['accuracy']['text']}.",
        f"- 완전성: {status['completeness']['text']}.",
        f"- 비교 가능성: {status['comparability']['text']}.",
        f"- {status['clarity']['text']}.",
        "",
    ]
    return lines


def _why_section(
    brief: Brief, picked: list[ProductCard], keywords: list[str], goods: list[str]
) -> list[str]:
    """관심 상품마다 왜 이 답인가, 답하지 못한 것은 이유 (ADR-0025 8절)."""
    lines = []
    if picked:
        lines += ["", "### 왜 이 답인가", ""]
        lines += [f"- **{c.name}**: {explain.cheapest(c, brief)['text']}" for c in picked]
        lines += ["", f"출처: {explain.provenance(brief)['text']}"]
    missing = explain.unanswered(brief, keywords, goods)
    if missing:
        lines += ["", "### 답하지 못한 것", ""]
        for m in missing:
            lines.append(f"- **{m['name']}**: " + "; ".join(m["reasons"]))
    return lines


def render_markdown(
    brief: Brief,
    run_label: str,
    keywords: list[str] | None = None,
    goods: list[str] | None = None,
    live: list[LiveRecord] | None = None,
    context: DataContext | None = None,
) -> str:
    keywords, goods = keywords or [], goods or []
    status = None
    if context is not None:
        status = {
            **brief_status(brief, context),
            "comparability": comparability("confirmed", context),
            "clarity": clarity("confirmed"),
        }
    cards = brief.cards
    confirmed = [c for c in cards if c.confirmed]
    lines = [
        f"# 생필품 가격 브리프: {brief.date} 조사",
        "",
        f"- 조사일: {brief.date} (이전 조사 {brief.previous_date})",
        f"- 비교: {', '.join(brief.chains)} 체인, 체인마다 점포 2곳 가격의 중앙값",
        f"- 상품 {len(cards)}개 (체인 3곳 이상 가격이 있는 상품). 데이터 {run_label}",
        "",
        "읽는 법",
        "",
        f"- **확인됨**: 두 조사 연속 가장 싼 체인. {_evidence('confirmed', live, status)}.",
        f"- **이번 조사**: 이번 조사에서만 가장 싼 체인. {_evidence('current', live, status)}.",
        "- **단위가격**: 참가격이 상품마다 정한 기준량(100g, 100ml, 1개 등)당 가격.",
        f"- **평소 가격**: 그 체인의 최근 {REGULAR_WINDOW}번 조사에서 세일 표기가 아닌 가격 중 "
        "가장 자주 나온 값. 세일인지 판정하지 않는다.",
        "- 가격 범위와 차이는 조사일의 관측값이다. 앞으로 어떻게 될지 말하지 않는다.",
        "",
        *_status_section(status),
        *_live_section(live),
        "## 체인별 가장 싼 상품 수",
        "",
        "| 체인 | 확인됨 | 이번 조사 |",
        "|---|---|---|",
    ]
    counts = brief.count_by_chain()
    for chain, (a, b) in sorted(counts.items(), key=lambda kv: (-kv[1][0], -kv[1][1])):
        lines.append(f"| {chain} | {a} | {b} |")
    lines.append("")
    lines.append("공동 1위는 체인마다 하나씩 센다.")
    lines += _position_section(brief)

    if keywords or goods:
        picked = [c for c in cards if _matches(c, keywords, goods)]
        lines += ["", f"## 관심 상품 ({len(picked)}개)", ""]
        lines += _product_table(picked) if picked else ["맞는 상품이 없다."]
        lines += _why_section(brief, picked, keywords, goods)
        ranking = _unit_ranking(brief, picked)
        if ranking:
            lines += ["", "## 관심 상품과 같은 분류의 단위가격 순위"] + ranking

    widest = sorted(confirmed, key=lambda c: c.gap, reverse=True)[:TOP]
    lines += ["", f"## 확인된 최저가 중 차이가 큰 상품 {len(widest)}개", ""]
    lines += _product_table(widest)

    changed = [c for c in cards if c.changed]
    lines += [
        "",
        f"## 이번에 가장 싼 체인이 바뀐 상품 ({len(changed)}개 중 {min(len(changed), TOP)}개)",
        "",
        "| 상품 | 이전 | 이번 | 이번 가격 |",
        "|---|---|---|---|",
    ]
    for c in sorted(changed, key=lambda c: c.gap, reverse=True)[:TOP]:
        lines.append(
            f"| {c.name} | {_chains(c.previous_cheapest)} | {_chains(c.cheapest)} | {_won(c.low)} |"
        )

    lines += _rise_section(brief)

    lines += [
        "",
        "## 이 브리프가 말하지 않는 것",
        "",
        "- 일시 할인인지, 평소 가격으로 돌아올지, 위 두 체인 밖의 인상이 이어질지, 품목 물가가 "
        "오를지는 적지 않는다. 지난 2년 자료로 검증했을 때 미리 정한 기준에 못 미쳤다.",
        "- 다른 체인보다 크게 싼 가격은 대부분 그 체인의 평소 가격이었다.",
        "- 조사가 대체로 2주 간격이라 그 사이의 짧은 할인은 보이지 않는다.",
        "",
        "출처: 한국소비자원 참가격 생필품 가격 정보 (공공데이터포털, 공공누리 제1유형)",
        "",
    ]
    return "\n".join(lines)


def render_csv(brief: Brief) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "good_id",
            "name",
            "category",
            "cheapest",
            "confirmed",
            "low",
            "high",
            "gap",
            "changed",
            "unit_price",
            "unit_label",
            "regular",
            "below_regular",
        ]  # fmt: skip
        + [f"price_{c}" for c in brief.chains]
    )
    for c in brief.cards:
        writer.writerow(
            [
                c.good_id,
                c.name,
                c.category or "",
                _chains(c.cheapest),
                _chains(c.confirmed),
                round(c.low),
                round(c.high),
                round(c.gap, 4),
                int(c.changed),
                "" if c.unit_price is None else round(c.unit_price, 1),
                c.unit_label or "",
                "" if c.cheapest_regular is None else round(c.cheapest_regular),
                "" if c.below_regular is None else round(c.below_regular, 4),
            ]
            + [round(c.prices[x]) if x in c.prices else "" for x in brief.chains]
        )
    return out.getvalue()
