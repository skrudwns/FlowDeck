"""근거 카드: 인사이트마다 "왜 믿어도 되는지"를 한 장에 모은다 (ADR-0025 1·2절).

카드 목록(`flowdeck.brief.catalog`)과 사전 등록 대장에서 만든다. 손으로 쓰는 칸은 카드 목록의
`limits`(언제 틀리나) 하나다.

숫자로 말하기(2절):
- 예측은 숫자 범위로 말하고 자연 빈도("10번 중 8~9번")를 붙인다.
- 근거의 튼튼함은 등급 어휘(검증된 예측 / 근거 약한 예측 / 관측)로만 말한다.
- "확실", "반드시", "보장" 같은 말은 쓰지 않는다(FORBIDDEN, 테스트가 막는다).
"""

from flowdeck.brief.catalog import DATA_SOURCES, PURPOSE_SCOPES, PURPOSES, Insight, per_ten
from flowdeck.brief.scoring import SCORED_KINDS
from flowdeck.brief.track_record import DOWNGRADED, LiveRecord, paired_text
from flowdeck.brief.track_record import MIN_DATES as LIVE_MIN_DATES
from flowdeck.trust.check import parse_pct, parse_pp_range
from flowdeck.trust.ledger import FDR_Q, GRADES, Note, Signal, fdr, signals_by_id, totals

FORBIDDEN = ("확실", "반드시", "보장", "틀림없", "무조건")
# 블라인드 적중률이 말하는 숫자보다 높게 나온 까닭으로 본 것 (AN-0015 사후 분석, 등급에 쓰지 않음)
BLIND_NOTE = (
    "그 기간은 다음 조사가 1주 뒤인 때가 절반이라 맞히기 쉬웠다."
    " 지금처럼 2주 뒤만 보면 지금 숫자에 가깝다(사후 분석)"
)


def _pct(x: float) -> str:
    return f"{x:.1%}"


def _row(name: str, value: str) -> tuple[str, str]:
    return (name, value)


def render_card(
    insight: Insight,
    notes: list[Note],
    live: LiveRecord | None = None,
    history: list | None = None,
) -> str:
    """history: 그 인사이트의 바뀐 기록(InsightChange). None이면 DB를 보지 않은 카드."""
    lines = [f"# 근거 카드: {insight.name}", "", "| 칸 | 내용 |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in card_rows(insight, notes, live, history)]
    lines += ["", "## 언제 틀리나", ""]
    lines += [f"- {limit}" for limit in insight.limits]
    lines += ["", f"출처: {insight.source}", ""]
    return "\n".join(lines)


def _question_text(insight: Insight, purposes: str) -> str:
    text = f"{insight.question} (질문 틀: {purposes})"
    scopes = [PURPOSE_SCOPES[p] for p in insight.answers if p in PURPOSE_SCOPES]
    return text + "".join(f". {scope}" for scope in scopes)


def card_rows(
    insight: Insight,
    notes: list[Note],
    live: LiveRecord | None = None,
    history: list | None = None,
) -> list[tuple[str, str]]:
    """근거 카드의 칸과 내용. 마크다운 카드와 API가 같이 쓴다."""
    purposes = ", ".join(PURPOSES[p] for p in insight.answers)
    rows = [
        _row("무엇에 답하나", _question_text(insight, purposes)),
        _row("종류", insight.label),
        _row("어떻게 쟀나", insight.rule),
        _row("잰 자료", insight.period),
    ]
    if insight.kind == "prediction":
        rows += _prediction_rows(insight, notes, live)
    else:
        rows.append(_row("얼마나 맞았나", "관측값이다. 앞으로 어떻게 될지 말하지 않는다"))
    rows.append(_row("자료", "; ".join(DATA_SOURCES[k] for k in insight.data)))
    rows.append(_row("바뀐 기록", _history_text(history)))
    return rows


def _prediction_rows(
    insight: Insight, notes: list[Note], live: LiveRecord | None
) -> list[tuple[str, str]]:
    rows = []
    signal, note = signals_by_id(notes)[insight.signal]
    if insight.low is not None:
        hit = (
            f"{_pct(insight.rate)} (95% 구간 {_pct(insight.low)}~{_pct(insight.high)}), "
            f"{per_ten(insight.low, insight.high)}"
        )
    else:
        hit = f"{_pct(insight.rate)}, 구간을 낼 수 없다({insight.dates}개 {insight.unit})"
    if insight.observation_only:
        hit += ". 단순 규칙보다 낫지 않아 브리프에는 적중률을 쓰지 않고 관측 사실로만 쓴다"
    if insight.tie_share is not None:
        hit += ". " + insight.tie_text()
    rows.append(_row("얼마나 맞았나", hit))
    diff = (insight.rate - insight.baseline) * 100
    better = f"{insight.baseline_rule}: {_pct(insight.baseline)}. 차이 {diff:+.1f}%p"
    if signal.diff != "-":
        better += f" (차이 구간 {signal.diff})"
    rows.append(_row("무엇보다 나은가", better))
    if insight.blind_rate is not None:
        blind = insight.blind_text()
        if insight.blind_outside:
            blind += f". {BLIND_NOTE}"
        rows.append(_row("처음 보는 기간에서는", blind))
    rows.append(_row("몇 번 쟀나", f"판정 {insight.judged:,}건, {insight.unit} {insight.dates}개"))
    rows.append(_row("등급 이유", grade_reason(insight, signal)))
    registered = (
        f"{note.status}. 규칙 커밋 {note.rules.short} ({note.rules.day}) → "
        f"결과 커밋 {note.results.short} ({note.results.day}), 대장 신호 {signal.id}"
    )
    if note.marks:
        registered += ". " + "; ".join(note.marks)
    rows.append(_row("규칙을 언제 정했나", registered))
    t = totals(notes)
    tested = ", ".join(f"{g} {t[g]}" for g in GRADES if t[g])
    family, passed = fdr(notes)
    if signal.id in family:
        mt = "통과" if signal.id in passed else "못 넘음"
        multiple = (
            f". 다중 검정(Benjamini-Hochberg, q = {FDR_Q:.2f}): 묶음 {len(family)}개 중 "
            f"{len(passed)}개 통과, 이 신호 {mt}(p = {signal.p})"
        )
    else:
        multiple = ". 이 신호는 p값이 없어 다중 검정 묶음에 들지 않는다"
    rows.append(_row("같이 시험한 것", f"대장의 신호 {sum(t.values())}개: {tested}{multiple}"))
    rows.append(_row("실제로는", _live_text(insight.key, live)))
    return rows


# AN-0010 등급 규칙: 판정한 조사일이 이만큼 안 되면 구간을 믿지 않는다
MIN_DATES = 10


def grade_reason(insight: Insight, signal: Signal) -> str:
    """등급이 왜 그렇게 나왔는지 대장 숫자로 (ADR-0025 8절, AN-0010 규칙)."""
    threshold = parse_pct(signal.threshold)
    diff = parse_pp_range(signal.diff)
    gap = (insight.rate - insight.baseline) * 100
    if insight.observation_only:
        return (
            f"단순 규칙({_pct(insight.baseline)})보다 낫지 않다(차이 {gap:+.1f}%p). "
            "적중률을 쓰지 않고 관측 사실로만 쓴다"
        )
    if insight.grade == "verified":
        return (
            f"검증됨: 구간 하한 {_pct(insight.low)} ≥ 기준 {threshold:.0%}, "
            f"기준선과의 차이 구간 하한 {diff[0] * 100:+.1f}%p > 0, "
            f"{insight.unit} {insight.dates}개, "
            "다중 검정 통과"
        )
    reasons = []
    if insight.dates < MIN_DATES:
        reasons.append(
            f"판정한 {insight.unit} 수가 {insight.dates}개로 {MIN_DATES}개 미만이라"
            " 구간을 믿지 않는다"
        )
    if insight.low is not None and threshold is not None and insight.low < threshold:
        reasons.append(f"구간 하한 {_pct(insight.low)}가 기준 {threshold:.0%}보다 낮다")
    if diff is not None and diff[0] <= 0:
        reasons.append(f"기준선과의 차이 구간 하한이 {diff[0] * 100:+.1f}%p로 0보다 크지 않다")
    return "근거 약함: " + "; ".join(reasons or ["점추정만 기준을 넘었다"])


def _live_text(key: str, live: LiveRecord | None) -> str:
    if key not in SCORED_KINDS:
        return "아직 채점하지 않는다. 내보낸 카드의 채점(ADR-0020)은 최저가 체인 카드만 한다"
    if live is None:
        return "내보낸 카드를 채점한다(ADR-0020). 이 카드에는 채점 결과를 붙이지 않았다"
    if not live.judged:
        return "채점한 브리프가 아직 없다"
    text = (
        f"채점한 브리프 {live.briefs}개, 판정 {live.judged:,}건 중 {live.hits:,}건 맞음"
        f"({_pct(live.rate)})"
    )
    if live.interval is not None:
        lo, hi = live.interval
        text += f", 95% 구간 {_pct(lo)}~{_pct(hi)}"
    else:
        text += f". 조사일 {LIVE_MIN_DATES}개 전이라 아직 판단 이름"
    lo, hi = live.sequence
    text += f". 감시: {live.status}(95% 신뢰 수열 {_pct(lo)}~{_pct(hi)})"
    if live.reason:
        text += f". {live.reason}"
    if live.status == DOWNGRADED:
        text += ". 적중률을 쓰지 않고 관측으로만 보인다"
    paired = paired_text(live)
    if paired:
        text += f". {paired}"
    if live.brier is not None:
        text += (
            f". Brier 점수 {live.brier:.3f}(기준선 비율이면 {live.brier_baseline:.3f}, "
            f"기술 점수 {live.skill:+.2f})"
        )
    return text


def _history_text(history: list | None) -> str:
    if history is None:
        return "이 카드에는 붙이지 않았다(DB를 보지 않음)"
    if not history:
        return "없음"
    return "; ".join(
        f"{c.changed_at:%Y-%m-%d} {c.old} → {c.new}({c.reason}{', ' + c.link if c.link else ''})"
        for c in history
    )
