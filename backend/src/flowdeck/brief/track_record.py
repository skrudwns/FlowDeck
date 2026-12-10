"""내보낸 카드의 실제 성적: 보정 점검과 감시 (ADR-0025 5절, 7절).

- 관측 단위는 채점한 조사일, 값은 그 조사일의 적중률(0~1). 조사일 사이는 독립으로 본다.
- 감시: Howard 외(2021)의 양쪽 정규 혼합 경계로 95% 신뢰 수열을 낸다. 몇 번을 들여다봐도
  잘못 울릴 확률이 5%를 넘지 않는다.
  - 상한이 백테스트 적중률보다 낮으면 "주의"
  - 상한이 기준선 적중률보다 낮으면 "강등": 그 카드는 적중률을 쓰지 않고 관측으로만 보인다.
    내리는 것은 자동, 올리는 것은 사람(ADR-0021). `restore`가 사람이 되돌린 기록을 남기고,
    그 뒤 감시는 되돌린 날 이후 조사일만 본다.
- 실제 적중률의 구간: 채점한 조사일이 10개 이상이면 조사일 블록 부트스트랩, 미만이면 조사일별
  적중률만 나열한다. 같은 조사일 카드끼리 독립이 아니라 판정 건수로 낸 구간은 너무 좁다.
- Brier 점수: 카드마다 (말한 적중률 - 맞음)². 기준선 점수는 같은 카드에 기준선 적중률을 말했다고
  보고 같은 식으로 잰다. 카드 종류마다 말한 비율이 하나라 이 점수는 보정(말한 비율이 실제와
  얼마나 가까운가)만 잰다.
"""

import math
import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from flowdeck.brief.catalog import CATALOG
from flowdeck.brief.scoring import SCORED_KINDS
from flowdeck.models import BriefClaim, InsightChange

ALPHA = 0.05
# 혼합 모수는 조사일 20개에서 경계가 가장 좁도록 고른다
TUNE_DATES = 20
# [0, 1] 값의 sub-Gaussian 분산 대리값 (Howard 외 2021, 5절 Hoeffding 전략)
VARIANCE_PROXY = 0.25
MIN_DATES = 10
BOOT = 2000

NORMAL, WATCH, DOWNGRADED, UNSCORED = "정상", "주의", "강등", "채점 전"
STATUS_FIELD = "status"
RESTORED = "사람 확인"


def lambert_w_minus1(x: float) -> float:
    """Lambert W 아래 가지 W₋₁(x), -1/e < x < 0. 뉴턴법."""
    if not -1 / math.e < x < 0:
        raise ValueError("W₋₁은 -1/e < x < 0에서만 정의한다")
    w = math.log(-x) - math.log(-math.log(-x))  # 0 가까이에서의 근사로 시작
    for _ in range(100):
        e = math.exp(w)
        step = (w * e - x) / (e * (w + 1))
        w -= step
        if abs(step) < 1e-12:
            break
    return w


def optimal_rho(m: float, alpha: float = ALPHA) -> float:
    """경계가 내재 시간 m에서 가장 좁은 혼합 모수 (Howard 외 2021, 식 21, l₀ = 1)."""
    return m / (-lambert_w_minus1(-(alpha**2) / math.e) - 1)


def mixture_boundary(v: float, rho: float, alpha: float = ALPHA) -> float:
    """양쪽 정규 혼합 경계 u(v) (Howard 외 2021, 식 14, l₀ = 1). α는 양쪽 합계."""
    return math.sqrt((v + rho) * math.log((v + rho) / (alpha**2 * rho)))


def confidence_sequence(values: list[float], alpha: float = ALPHA) -> tuple[float, float]:
    """[0, 1] 값의 평균에 대한 95% 신뢰 수열의 지금 구간. 언제 멈춰 봐도 덮을 확률 ≥ 1 - α."""
    t = len(values)
    rho = optimal_rho(TUNE_DATES * VARIANCE_PROXY, alpha)
    radius = mixture_boundary(t * VARIANCE_PROXY, rho, alpha) / t
    mean = sum(values) / t
    return max(0.0, mean - radius), min(1.0, mean + radius)


def block_bootstrap(by_date: list[tuple[int, int]], seed: int = 0) -> tuple[float, float]:
    """조사일 블록 부트스트랩 95% 구간. by_date: (맞음, 판정) 조사일마다."""
    rng = random.Random(seed)
    rates = []
    for _ in range(BOOT):
        pick = [by_date[rng.randrange(len(by_date))] for _ in by_date]
        rates.append(sum(h for h, _ in pick) / sum(n for _, n in pick))
    rates.sort()
    return rates[int(0.025 * BOOT)], rates[int(0.975 * BOOT) - 1]


@dataclass(frozen=True)
class DateScore:
    day: date
    hits: int
    judged: int

    @property
    def rate(self) -> float:
        return self.hits / self.judged


@dataclass(frozen=True)
class LiveRecord:
    """카드 종류 하나의 실제 성적."""

    kind: str
    dates: list[DateScore] = field(default_factory=list)
    # (말한 적중률, 맞음): 말한 적중률을 남긴 카드만
    stated: list[tuple[float, bool]] = field(default_factory=list)
    status: str = UNSCORED
    # 강등·주의 이유, 강등이면 강등한 날
    reason: str = ""
    since: date | None = None  # 사람이 되돌린 뒤라면 그 날. 감시는 이 날 이후 조사일만 본다

    @property
    def briefs(self) -> int:
        return len(self.dates)

    @property
    def judged(self) -> int:
        return sum(d.judged for d in self.dates)

    @property
    def hits(self) -> int:
        return sum(d.hits for d in self.dates)

    @property
    def rate(self) -> float | None:
        return self.hits / self.judged if self.judged else None

    @property
    def backtest(self) -> float:
        return CATALOG[self.kind].rate

    @property
    def baseline(self) -> float:
        return CATALOG[self.kind].baseline

    @property
    def interval(self) -> tuple[float, float] | None:
        """조사일 10개 이상이면 블록 부트스트랩 구간. 미만이면 None(조사일별로 보인다)."""
        if len(self.dates) < MIN_DATES:
            return None
        return block_bootstrap([(d.hits, d.judged) for d in self.dates])

    @property
    def sequence(self) -> tuple[float, float] | None:
        """조사일별 적중률 평균의 95% 신뢰 수열."""
        if not self.dates:
            return None
        return confidence_sequence([d.rate for d in self.dates])

    @property
    def stated_rate(self) -> float | None:
        if not self.stated:
            return None
        return sum(p for p, _ in self.stated) / len(self.stated)

    @property
    def brier(self) -> float | None:
        if not self.stated:
            return None
        return sum((p - hit) ** 2 for p, hit in self.stated) / len(self.stated)

    @property
    def brier_baseline(self) -> float | None:
        if not self.stated:
            return None
        b = self.baseline
        return sum((b - hit) ** 2 for _, hit in self.stated) / len(self.stated)

    @property
    def skill(self) -> float | None:
        """Brier 기술 점수 = 1 - 우리 점수 / 기준선 점수.

        0보다 크면 말한 비율이 기준선 비율보다 실제에 가깝다.
        """
        ours, base = self.brier, self.brier_baseline
        if ours is None or not base:
            return None
        return 1 - ours / base

    @property
    def downgraded(self) -> bool:
        return self.status == DOWNGRADED


def judge_status(record: LiveRecord) -> tuple[str, str]:
    """신뢰 수열로 본 상태와 이유. 강등에서 되돌리는 판단은 하지 않는다."""
    seq = record.sequence
    if seq is None:
        return UNSCORED, ""
    upper = seq[1]
    if upper < record.baseline:
        return DOWNGRADED, (
            f"실제 적중률 95% 신뢰 수열 상한 {upper:.1%}가 기준선 {record.baseline:.1%}보다 낮다"
            f"(채점한 조사일 {record.briefs}개)"
        )
    if upper < record.backtest:
        return WATCH, (
            f"실제 적중률 95% 신뢰 수열 상한 {upper:.1%}가 되짚어 본 적중률 "
            f"{record.backtest:.1%}보다 낮다(채점한 조사일 {record.briefs}개)"
        )
    return NORMAL, ""


def _last_changes(session: Session) -> dict[str, InsightChange]:
    rows = session.scalars(
        select(InsightChange)
        .where(InsightChange.field == STATUS_FIELD)
        .order_by(InsightChange.changed_at, InsightChange.id)
    ).all()
    return {row.insight: row for row in rows}


def live_records(session: Session) -> list[LiveRecord]:
    """채점한 카드로 종류마다 실제 성적과 상태를 낸다. DB에 쓰지 않는다."""
    last = _last_changes(session)
    rows = session.execute(
        select(BriefClaim.kind, BriefClaim.survey_date, BriefClaim.hit, BriefClaim.stated_rate)
        .where(BriefClaim.scored_date.is_not(None), BriefClaim.hit.is_not(None))
        .order_by(BriefClaim.survey_date)
    ).all()
    out = []
    for kind in SCORED_KINDS:
        change = last.get(kind)
        since = None
        if change is not None and change.new == NORMAL and change.old == DOWNGRADED:
            since = change.changed_at.date()
        counts: dict[date, list[int]] = defaultdict(lambda: [0, 0])
        stated = []
        for k, day, hit, rate in rows:
            if k != kind or (since is not None and day <= since):
                continue
            counts[day][0] += int(hit)
            counts[day][1] += 1
            if rate is not None:
                stated.append((rate, bool(hit)))
        dates = [DateScore(day, h, n) for day, (h, n) in sorted(counts.items())]
        record = LiveRecord(kind, dates, stated, since=since)
        status, reason = judge_status(record)
        if change is not None and change.new == DOWNGRADED:
            # 강등은 사람이 되돌릴 때까지 유지한다
            status, reason = DOWNGRADED, change.reason
        out.append(LiveRecord(kind, dates, stated, status, reason, since))
    return out


def record_changes(session: Session, records: list[LiveRecord]) -> list[InsightChange]:
    """상태가 바뀐 카드를 바뀐 기록에 남긴다. 남긴 기록. 커밋은 부르는 쪽."""
    last = _last_changes(session)
    added = []
    for r in records:
        if r.status == UNSCORED:
            continue
        old = last[r.kind].new if r.kind in last else NORMAL
        if r.status == old:
            continue
        change = InsightChange(
            insight=r.kind, field=STATUS_FIELD, old=old, new=r.status,
            reason=r.reason or "실제 적중률 95% 신뢰 수열 상한이 되짚어 본 적중률 위로 돌아왔다",
        )  # fmt: skip
        session.add(change)
        added.append(change)
    session.flush()
    return added


def restore(session: Session, insight: str, reason: str, link: str | None = None) -> InsightChange:
    """사람이 강등을 되돌린다. 그 뒤 감시는 오늘 이후 조사일만 본다. 커밋은 부르는 쪽."""
    last = _last_changes(session).get(insight)
    if last is None or last.new != DOWNGRADED:
        raise ValueError(f"{insight}는 강등 상태가 아니다")
    if not reason.strip():
        raise ValueError("되돌리는 이유를 적어야 한다")
    change = InsightChange(
        insight=insight, field=STATUS_FIELD, old=DOWNGRADED, new=NORMAL,
        reason=f"{RESTORED}: {reason.strip()}", link=link,
    )  # fmt: skip
    session.add(change)
    session.flush()
    return change


def changes(session: Session, insight: str | None = None) -> list[InsightChange]:
    """바뀐 기록, 오래된 것부터."""
    query = select(InsightChange).order_by(InsightChange.changed_at, InsightChange.id)
    if insight is not None:
        query = query.where(InsightChange.insight == insight)
    return list(session.scalars(query))


def downgrade_text(record: LiveRecord) -> str:
    """강등한 카드의 근거 한 줄. 적중률을 쓰지 않는다."""
    return (
        f"관측 사실. 실제 성적 감시에서 자동 강등했다({record.reason}). "
        "적중률은 적지 않는다. 사람이 다시 확인하기 전까지 그대로다"
    )
