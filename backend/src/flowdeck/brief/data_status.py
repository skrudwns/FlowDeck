"""답 항목마다 붙이는 자료 상태 (ADR-0025 6절).

Eurostat 품질 구성요소 중 사용자가 판단에 쓰는 것만 보인다.

- 시의성: 기준일, 오늘까지 며칠, 다음 조사 예상일(최근 조사 간격의 중앙값). 마지막 조사일이
  STALE_DAYS일보다 오래되면 예측 항목에 "자료 지연"을 붙인다.
- 정확성: 그 조사일 자료가 온 수집 실행의 자료 검사 결과(ADR-0015). 검사에 걸린 실행의 자료는
  관측 테이블에 들어가지 않으므로(ADR-0018) 여기 오는 실행은 통과했거나 사람이 받아들인 것이다.
- 완전성: 가격이 있는 체인·점포·상품 수. 상품 단위 답이면 그 상품의 체인·점포 수.
- 비교 가능성: 규칙·출처가 바뀐 날(카드 목록 판, 바뀐 기록).
- 명확성: 출처와 이용 조건 문구.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from flowdeck.brief.cards import Brief
from flowdeck.brief.catalog import CATALOG, CATALOG_VERSION, DATA_SOURCES
from flowdeck.models import PriceObservation, RecordRun

STALE_DAYS = 21
# 다음 조사 예상일을 낼 때 보는 최근 조사일 수
RECENT_DATES = 10
KST = ZoneInfo("Asia/Seoul")
DELAYED = "자료 지연"


@dataclass(frozen=True)
class RunCheck:
    """수집 실행 하나의 자료 검사 결과."""

    run_id: int
    verdict: str | None
    checks: tuple[dict[str, Any], ...] = ()

    @property
    def passed(self) -> int:
        return sum(bool(c.get("passed")) for c in self.checks)

    @property
    def failed(self) -> list[str]:
        return [f"{c.get('name')}: {c.get('message')}" for c in self.checks if not c.get("passed")]


@dataclass(frozen=True)
class DataContext:
    """브리프 밖에서 가져오는 자료 상태 재료. DB 없이 테스트하려고 따로 둔다."""

    today: date
    # 최근 조사일, 오래된 것부터 (브리프 조사일 포함)
    survey_dates: tuple[date, ...] = ()
    runs: tuple[RunCheck, ...] = ()
    # 인사이트 → [(날짜, 무엇이 바뀌었나)]
    changes: dict[str, list[tuple[date, str]]] = field(default_factory=dict)


def today_kst() -> date:
    return datetime.now(KST).date()


def load_context(session: Session, brief: Brief, today: date | None = None) -> DataContext:
    from flowdeck.brief import track_record

    days = session.scalars(
        select(PriceObservation.survey_date)
        .distinct()
        .order_by(PriceObservation.survey_date.desc())
        .limit(RECENT_DATES)
    ).all()
    runs = session.scalars(select(RecordRun).where(RecordRun.id.in_(brief.run_ids))).all()
    changes: dict[str, list[tuple[date, str]]] = defaultdict(list)
    for c in track_record.changes(session):
        changes[c.insight].append((c.changed_at.date(), f"{c.old} → {c.new}"))
    return DataContext(
        today=today or today_kst(),
        survey_dates=tuple(sorted(days)),
        runs=tuple(
            RunCheck(r.id, r.verdict, tuple(r.checks or ()))
            for r in sorted(runs, key=lambda r: r.id)
        ),
        changes=dict(changes),
    )


def timeliness(brief: Brief, ctx: DataContext) -> dict[str, Any]:
    day = date.fromisoformat(brief.date)
    age = (ctx.today - day).days
    dates = [d for d in ctx.survey_dates if d <= day] or [day]
    gaps = [(b - a).days for a, b in zip(dates, dates[1:], strict=False)]
    gap = round(median(gaps)) if gaps else None
    next_expected = date.fromordinal(day.toordinal() + gap) if gap else None
    stale = age > STALE_DAYS
    overdue = next_expected is not None and ctx.today > next_expected
    text = f"기준일 {brief.date}, 오늘까지 {age}일"
    if next_expected:
        text += f", 다음 조사 예상 {next_expected.isoformat()}(최근 조사 간격 {gap}일 기준)"
        if overdue:
            text += ". 예상일이 지났는데 새 조사 자료가 아직 없다"
    if stale:
        text += f". {STALE_DAYS}일보다 오래돼 예측 항목에 '{DELAYED}'를 붙인다"
    return {
        "survey_date": brief.date,
        "age_days": age,
        "next_expected": next_expected.isoformat() if next_expected else None,
        "interval_days": gap,
        "stale": stale,
        "overdue": overdue,
        "text": text,
    }


def accuracy(brief: Brief, ctx: DataContext) -> dict[str, Any]:
    if not brief.run_ids:
        return {
            "runs": [],
            "text": "처음 채워 넣은 이력 자료다. 수집 실행의 자료 검사 기록이 없다",
        }
    found = {r.run_id: r for r in ctx.runs}
    runs, parts = [], []
    for rid in brief.run_ids:
        r = found.get(rid)
        if r is None:
            runs.append({"run_id": rid, "verdict": None, "passed": None, "total": None})
            parts.append(f"#{rid} 검사 기록 없음")
            continue
        runs.append(
            {"run_id": rid, "verdict": r.verdict, "passed": r.passed, "total": len(r.checks),
             "failed": r.failed}
        )  # fmt: skip
        verdict = {"pass": "통과", "accepted": "사람이 받아들임"}.get(r.verdict or "", r.verdict)
        parts.append(f"#{rid} 검사 {r.passed}/{len(r.checks)} {verdict}")
    return {"runs": runs, "text": "수집 실행 " + ", ".join(parts)}


def completeness(brief: Brief) -> dict[str, Any]:
    return {
        "chains": brief.chains_priced,
        "stores": brief.stores_priced,
        "goods": brief.goods_priced,
        "cards": len(brief.cards),
        "text": (
            f"이번 조사에 가격이 있는 체인 {brief.chains_priced}곳, 점포 {brief.stores_priced}곳, "
            f"상품 {brief.goods_priced}개. "
            f"체인 3곳 이상 가격이 있어 카드를 만든 상품 {len(brief.cards)}개"
        ),
    }


def comparability(insight: str, ctx: DataContext) -> dict[str, Any]:
    info = CATALOG[insight]
    events = []
    if info.kind == "prediction":
        events.append((CATALOG_VERSION, "카드 목록 판(적중률·규칙을 마지막으로 바꾼 날)"))
    events += [(d.isoformat(), what) for d, what in ctx.changes.get(insight, [])]
    text = "; ".join(f"{d} {what}" for d, what in events) or "바뀐 기록 없음"
    return {"changes": [{"date": d, "what": w} for d, w in events], "text": text}


def clarity(insight: str) -> dict[str, Any]:
    sources = [DATA_SOURCES[k] for k in CATALOG[insight].data]
    return {"sources": sources, "text": "출처: " + "; ".join(sources)}


def brief_status(brief: Brief, ctx: DataContext) -> dict[str, Any]:
    """브리프 전체의 자료 상태."""
    return {
        "timeliness": timeliness(brief, ctx),
        "accuracy": accuracy(brief, ctx),
        "completeness": completeness(brief),
    }


def item_status(
    insight: str, target: dict[str, Any], brief: Brief, ctx: DataContext, base: dict[str, Any]
) -> dict[str, Any]:
    """답 항목 하나의 자료 상태. base는 brief_status 결과."""
    whole = base["completeness"]
    card = next((c for c in brief.cards if c.good_id == target.get("good_id")), None)
    if card is not None:
        stores = sum(card.stores.values())
        complete = {
            "chains": len(card.prices),
            "stores": stores,
            "text": f"이 상품은 체인 {len(card.prices)}곳, 점포 {stores}곳 가격으로 계산했다",
        }
    else:
        complete = whole
    prediction = CATALOG[insight].kind == "prediction" and not CATALOG[insight].observation_only
    return {
        "timeliness": base["timeliness"],
        "accuracy": base["accuracy"],
        "completeness": complete,
        "comparability": comparability(insight, ctx),
        "clarity": clarity(insight),
        "delayed": prediction and base["timeliness"]["stale"],
    }


def delayed_note(base: dict[str, Any]) -> str:
    age = base["timeliness"]["age_days"]
    return f"{DELAYED}: 마지막 조사일이 {age}일 전이다. 적중률을 그대로 믿기 어렵다"
