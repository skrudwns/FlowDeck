"""신뢰도: 인사이트 목록, 근거 카드, 대장과 실제 성적 (ADR-0025 "어디에 보이나").

대장은 git 대신 `docs/analysis/ledger.json`에서 읽는다(`flowdeck trust ledger --write`가 만들고
CI가 최신인지 본다).
"""

from fastapi import APIRouter, HTTPException

from flowdeck.api.deps import SessionDep
from flowdeck.api.schemas import (
    AnalysisOut,
    ChangeOut,
    EvidenceOut,
    EvidenceRow,
    InsightOut,
    LiveOut,
    SignalOut,
    TrustOut,
)
from flowdeck.brief import track_record
from flowdeck.brief.catalog import CATALOG, Insight
from flowdeck.brief.render import KIND_NAMES
from flowdeck.trust.card import card_rows
from flowdeck.trust.ledger import FDR_Q, Note, fdr, read_ledger_json, totals

router = APIRouter(tags=["trust"])


def _insight(info: Insight, monitor: dict[str, str]) -> InsightOut:
    return InsightOut(
        key=info.key, name=info.name, label=info.label, question=info.question,
        rate=info.rate, low=info.low, high=info.high, baseline=info.baseline,
        signal=info.signal, monitor=monitor.get(info.key),
    )  # fmt: skip


def _pair(x: tuple[float, float] | None) -> list[float] | None:
    return list(x) if x else None


def _live(r: track_record.LiveRecord) -> LiveOut:
    return LiveOut(
        kind=r.kind, name=KIND_NAMES[r.kind], briefs=r.briefs, judged=r.judged, hits=r.hits,
        rate=r.rate, interval=_pair(r.interval), sequence=_pair(r.sequence),
        status=r.status, reason=r.reason,
        stated_rate=r.stated_rate, backtest=r.backtest, baseline=r.baseline, brier=r.brier,
        brier_baseline=r.brier_baseline, skill=r.skill,
        paired=r.paired, baseline_live=r.baseline_live, paired_diff=r.paired_diff,
        paired_interval=_pair(r.paired_interval), paired_sequence=_pair(r.paired_sequence),
    )  # fmt: skip


def _analysis(n: Note) -> AnalysisOut:
    return AnalysisOut(
        analysis=n.analysis, title=n.title, path=n.path, status=n.status,
        rules_commit=n.rules.short if n.rules else None,
        rules_day=n.rules.day.isoformat() if n.rules else None,
        results_commit=n.results.short if n.results else None,
        results_day=n.results.day.isoformat() if n.results else None,
        acknowledged=[c.short for c in n.acknowledged],
        unacknowledged=[c.short for c in n.rule_changes], marks=list(n.marks),
    )  # fmt: skip


@router.get("/insights")
def list_insights(session: SessionDep) -> list[InsightOut]:
    """카드 목록의 인사이트. 채점하는 카드는 실제 성적 감시 상태가 붙는다."""
    monitor = {r.kind: r.status for r in track_record.live_records(session)}
    return [_insight(info, monitor) for info in CATALOG.values()]


@router.get("/insights/{key}/evidence")
def get_evidence(key: str, session: SessionDep) -> EvidenceOut:
    """근거 카드: 무엇에 답하나, 얼마나 맞았나, 무엇보다 나은가, 규칙을 언제 정했나, 실제로는 등."""
    info = CATALOG.get(key)
    if info is None:
        raise HTTPException(404, f"모르는 인사이트: {key}")
    live = next((r for r in track_record.live_records(session) if r.kind == key), None)
    history = track_record.changes(session, key)
    rows = card_rows(info, read_ledger_json(), live, history)
    return EvidenceOut(
        key=key, name=info.name, label=info.label,
        rows=[EvidenceRow(field=f, value=v) for f, v in rows],
        limits=list(info.limits), source=info.source,
    )  # fmt: skip


@router.get("/trust")
def get_trust(session: SessionDep) -> TrustOut:
    """사전 등록 대장, 시험한 모든 신호와 다중 검정, 실제 성적, 바뀐 기록."""
    notes = read_ledger_json()
    family, passed = fdr(notes)
    live = track_record.live_records(session)
    monitor = {r.kind: r.status for r in live}
    signals = [
        SignalOut(
            id=s.id, name=s.name, grade=s.grade, rate=s.rate, interval=s.interval,
            threshold=s.threshold, baseline=s.baseline, diff=s.diff, p=s.p,
            multiple_testing=(
                None if s.id not in family else ("통과" if s.id in passed else "못 넘음")
            ),
            judged=s.judged, units=f"{s.units} {s.unit}".strip(), analysis_status=n.status,
        )
        for n in notes
        for s in n.signals
    ]  # fmt: skip
    return TrustOut(
        insights=[_insight(info, monitor) for info in CATALOG.values()],
        live=[_live(r) for r in live],
        analyses=[_analysis(n) for n in notes],
        signals=signals,
        totals=totals(notes),
        fdr_q=FDR_Q,
        fdr_family=len(family),
        fdr_passed=len(passed),
        changes=[ChangeOut.model_validate(c) for c in reversed(track_record.changes(session))],
    )
