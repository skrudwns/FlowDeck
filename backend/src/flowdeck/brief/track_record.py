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
- 단순 규칙과 짝 비교 (AN-0014): 같은 카드에 단순 규칙이 이름 붙였을 체인도 채점한다. 조사일마다
  (카드 적중 - 단순 규칙 적중) / 판정 수는 [-1, 1] 값이고, 이 평균의 신뢰 수열 상한이 0보다 낮으면
  "강등"이다. 신뢰 수열은 지금까지 조건부 평균들의 평균을 덮으므로 조사일 사이 자기상관이 있어도
  성립한다. 다만 [-1, 1] 범위만 가정해 넓다(조사일 26개에서 ±0.60). 그래서 크게 못할 때만
  강등한다. 차이 구간은 이웃 조사일이 닮아서(AN-0014 자기상관 +0.54~0.58) 3개 조사일 이동 블록
  부트스트랩으로 내고, 짝지은 조사일 10개 이상에서 그 상한이 0보다 낮으면 "주의"다.
- 최근 경고 (AN-0014): 누적 평균은 성능이 바뀌면 늦게 따라간다. 최근 6개 조사일 적중률의 t 구간
  상한이 되짚어 본 적중률보다 낮으면 "주의"다. 고정 창을 여러 번 보는 보조 경고라 잘못 울릴 수
  있고, 그래서 강등에는 쓰지 않는다.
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
# 차이 구간의 이동 블록 길이(조사일)와 최근 경고의 창 (AN-0014)
BLOCK = 3
WINDOW = 6
T_975 = {5: 2.571}  # 자유도 WINDOW - 1의 t 분포 97.5% 분위수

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


def confidence_sequence(
    values: list[float], alpha: float = ALPHA, low: float = 0.0, high: float = 1.0
) -> tuple[float, float]:
    """[low, high] 값의 평균에 대한 95% 신뢰 수열의 지금 구간. 언제 멈춰 봐도 덮을 확률 ≥ 1 - α.

    분산 대리값은 (high - low)² / 4. [0, 1]이면 1/4.
    """
    t = len(values)
    proxy = (high - low) ** 2 / 4
    rho = optimal_rho(TUNE_DATES * proxy, alpha)
    radius = mixture_boundary(t * proxy, rho, alpha) / t
    mean = sum(values) / t
    return max(low, mean - radius), min(high, mean + radius)


def block_bootstrap(by_date: list[tuple[int, int]], seed: int = 0) -> tuple[float, float]:
    """조사일 블록 부트스트랩 95% 구간. by_date: (맞음, 판정) 조사일마다."""
    rng = random.Random(seed)
    rates = []
    for _ in range(BOOT):
        pick = [by_date[rng.randrange(len(by_date))] for _ in by_date]
        rates.append(sum(h for h, _ in pick) / sum(n for _, n in pick))
    rates.sort()
    return rates[int(0.025 * BOOT)], rates[int(0.975 * BOOT) - 1]


def moving_block_bootstrap(
    pairs: list[tuple[int, int, int]], length: int = BLOCK, seed: int = 0
) -> tuple[float, float]:
    """(카드 적중 - 단순 규칙 적중) 비율의 이동 블록 부트스트랩 95% 구간 (Künsch 1989).

    pairs: (카드 맞음, 단순 규칙 맞음, 짝 판정) 조사일마다, 오래된 것부터.
    """
    rng = random.Random(seed)
    n = len(pairs)
    length = min(length, n)
    blocks = math.ceil(n / length)
    diffs = []
    for _ in range(BOOT):
        pick = []
        for _ in range(blocks):
            start = rng.randrange(n - length + 1)
            pick.extend(pairs[start : start + length])
        pick = pick[:n]
        diffs.append(sum(h - b for h, b, _ in pick) / sum(m for _, _, m in pick))
    diffs.sort()
    return diffs[int(0.025 * BOOT)], diffs[int(0.975 * BOOT) - 1]


@dataclass(frozen=True)
class DateScore:
    day: date
    hits: int
    judged: int
    # 단순 규칙도 채점한 카드만: 그 판정 수, 카드 맞음, 단순 규칙 맞음
    paired: int = 0
    paired_hits: int = 0
    base_hits: int = 0

    @property
    def rate(self) -> float:
        return self.hits / self.judged

    @property
    def diff(self) -> float:
        """이 조사일의 (카드 적중 - 단순 규칙 적중) 비율. 짝이 없으면 쓰지 않는다."""
        return (self.paired_hits - self.base_hits) / self.paired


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

    @property
    def paired_dates(self) -> list[DateScore]:
        return [d for d in self.dates if d.paired]

    @property
    def paired(self) -> int:
        return sum(d.paired for d in self.dates)

    @property
    def baseline_live(self) -> float | None:
        """같은 카드에서 단순 규칙의 실제 적중률."""
        if not self.paired:
            return None
        return sum(d.base_hits for d in self.dates) / self.paired

    @property
    def paired_diff(self) -> float | None:
        """짝지은 카드에서 (카드 적중률 - 단순 규칙 적중률)."""
        if not self.paired:
            return None
        return sum(d.paired_hits - d.base_hits for d in self.dates) / self.paired

    @property
    def paired_sequence(self) -> tuple[float, float] | None:
        """조사일별 차이 평균의 95% 신뢰 수열."""
        dates = self.paired_dates
        if not dates:
            return None
        return confidence_sequence([d.diff for d in dates], low=-1.0, high=1.0)

    @property
    def paired_interval(self) -> tuple[float, float] | None:
        """짝지은 조사일 10개 이상이면 차이의 이동 블록 부트스트랩 구간."""
        dates = self.paired_dates
        if len(dates) < MIN_DATES:
            return None
        return moving_block_bootstrap([(d.paired_hits, d.base_hits, d.paired) for d in dates])

    @property
    def recent(self) -> tuple[float, float] | None:
        """최근 WINDOW개 조사일 적중률의 평균과 t 구간 상한. 조사일이 모자라면 None."""
        if len(self.dates) < WINDOW:
            return None
        rates = [d.rate for d in self.dates[-WINDOW:]]
        mean = sum(rates) / WINDOW
        sd = math.sqrt(sum((r - mean) ** 2 for r in rates) / (WINDOW - 1))
        return mean, mean + T_975[WINDOW - 1] * sd / math.sqrt(WINDOW)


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
    paired = record.paired_sequence
    if paired is not None and paired[1] < 0:
        return DOWNGRADED, (
            f"같은 카드에서 단순 규칙과 비교한 적중률 차이의 95% 신뢰 수열 상한이 "
            f"{paired[1] * 100:+.1f}%p로 0보다 낮다(짝지은 조사일 {len(record.paired_dates)}개)"
        )
    if upper < record.backtest:
        return WATCH, (
            f"실제 적중률 95% 신뢰 수열 상한 {upper:.1%}가 되짚어 본 적중률 "
            f"{record.backtest:.1%}보다 낮다(채점한 조사일 {record.briefs}개)"
        )
    block = record.paired_interval
    if block is not None and block[1] < 0:
        return WATCH, (
            f"같은 카드에서 단순 규칙과 비교한 적중률 차이의 95% 구간 상한이 "
            f"{block[1] * 100:+.1f}%p로 0보다 낮다(짝지은 조사일 {len(record.paired_dates)}개)"
        )
    recent = record.recent
    if recent is not None and recent[1] < record.backtest:
        return WATCH, (
            f"최근 {WINDOW}개 조사일 적중률 {recent[0]:.1%}(t 구간 상한 {recent[1]:.1%})가 "
            f"되짚어 본 적중률 {record.backtest:.1%}보다 낮다. 보조 경고라 잘못 울릴 수 있다"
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
        select(
            BriefClaim.kind, BriefClaim.survey_date, BriefClaim.hit,
            BriefClaim.stated_rate, BriefClaim.baseline_hit,
        )
        .where(BriefClaim.scored_date.is_not(None), BriefClaim.hit.is_not(None))
        .order_by(BriefClaim.survey_date)
    ).all()  # fmt: skip
    out = []
    for kind in SCORED_KINDS:
        change = last.get(kind)
        since = None
        if change is not None and change.new == NORMAL and change.old == DOWNGRADED:
            since = change.changed_at.date()
        # 조사일마다 [맞음, 판정, 짝 판정, 짝 카드 맞음, 단순 규칙 맞음]
        counts: dict[date, list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0])
        stated = []
        for k, day, hit, rate, base_hit in rows:
            if k != kind or (since is not None and day <= since):
                continue
            c = counts[day]
            c[0] += int(hit)
            c[1] += 1
            if base_hit is not None:
                c[2] += 1
                c[3] += int(hit)
                c[4] += int(base_hit)
            if rate is not None:
                stated.append((rate, bool(hit)))
        dates = [DateScore(day, *c) for day, c in sorted(counts.items())]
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


def paired_text(record: LiveRecord) -> str | None:
    """같은 카드에서 단순 규칙과 비교한 한 줄. 짝지은 카드가 없으면 None."""
    if not record.paired:
        return None
    text = (
        f"같은 카드에 단순 규칙을 썼다면 {record.baseline_live:.1%}, "
        f"차이 {record.paired_diff * 100:+.1f}%p(짝지은 판정 {record.paired:,}건"
    )
    block = record.paired_interval
    if block is not None:
        text += f", 95% 구간 {block[0] * 100:+.1f}~{block[1] * 100:+.1f}%p)"
    else:
        text += f", 조사일 {MIN_DATES}개 전이라 구간은 아직)"
    return text


def downgrade_text(record: LiveRecord) -> str:
    """강등한 카드의 근거 한 줄. 적중률을 쓰지 않는다."""
    return (
        f"관측 사실. 실제 성적 감시에서 자동 강등했다({record.reason}). "
        "적중률은 적지 않는다. 사람이 다시 확인하기 전까지 그대로다"
    )
