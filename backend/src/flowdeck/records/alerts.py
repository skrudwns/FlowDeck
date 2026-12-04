"""레코드 작업 알림을 문제 구간 단위로 보낸다. 규칙과 이유는 docs/adr/0016.

Healthchecks는 체크가 down으로 바뀔 때 메일을 보낸다. 통과와 격리가 번갈아 나오면(AN-0006,
다나와 개편 뒤 판매처 행 수) 체크가 up과 down을 오가며 바뀔 때마다 메일이 온다. 그래서

- 열린 구간이 없을 때 통과하지 못한 실행이 나오면 구간을 열고 /fail을 보낸다 (메일 한 통).
- 구간이 열려 있는 동안은 통과든 아니든 /log를 보낸다. 상태가 바뀌지 않아 메일이 없다.
- RECOVERY_PASSES번 연속 통과하거나 사람이 받아들이면(accept) 닫는다. 닫힌 뒤 신호는 성공이다.

step()은 DB 없이 돈다. 분석 노트(AN-0007)에서 같은 규칙을 시간마다 돌려 본다.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from flowdeck.models import RecordIncident, RecordRun
from flowdeck.records.runner import PASSED_VERDICTS

# 처음 값 (ADR-0016)
RECOVERY_PASSES = 3


@dataclass(frozen=True)
class IncidentState:
    open: bool = False
    # 열린 구간에서 지금까지 이어진 연속 통과 수
    passes: int = 0


@dataclass(frozen=True)
class Step:
    # success / fail / log (monitor.SIGNAL_SUFFIX)
    signal: str
    # opened / ongoing / recovered / none
    event: str
    state: IncidentState


def step(state: IncidentState, passed: bool) -> Step:
    if not state.open:
        if passed:
            return Step("success", "none", state)
        return Step("fail", "opened", IncidentState(open=True))
    if not passed:
        return Step("log", "ongoing", IncidentState(open=True))
    passes = state.passes + 1
    if passes >= RECOVERY_PASSES:
        return Step("success", "recovered", IncidentState())
    return Step("log", "ongoing", IncidentState(open=True, passes=passes))


def open_incident(session: Session, job: str) -> RecordIncident | None:
    return session.scalar(
        select(RecordIncident).where(RecordIncident.job == job, RecordIncident.closed_at.is_(None))
    )


def _passes_since(session: Session, incident: RecordIncident, run: RecordRun) -> int:
    """구간을 연 뒤 이번 실행 전까지, 가장 최근부터 이어진 통과 실행 수."""
    verdicts = session.scalars(
        select(RecordRun.verdict)
        .where(
            RecordRun.job == incident.job,
            RecordRun.started_at > incident.opened_at,
            RecordRun.id != run.id,
            RecordRun.started_at < run.started_at,
        )
        .order_by(RecordRun.started_at.desc())
    )
    count = 0
    for verdict in verdicts:
        if verdict not in PASSED_VERDICTS:
            break
        count += 1
    return count


def reason(run: RecordRun) -> str:
    if run.status != "done":
        return f"{run.status}: {run.error_message or ''}".strip()
    failed = [c["name"] for c in run.checks or [] if not c["passed"]]
    return f"격리: {', '.join(failed)}"


@dataclass(frozen=True)
class AlertDecision:
    signal: str
    # 신호 본문 첫 줄
    headline: str


def decide(session: Session, run: RecordRun, now: datetime) -> AlertDecision:
    """이번 실행으로 문제 구간을 열거나 닫고, 보낼 신호를 정한다."""
    incident = open_incident(session, run.job)
    passed = run.verdict in PASSED_VERDICTS
    state = IncidentState()
    if incident is not None:
        state = IncidentState(open=True, passes=_passes_since(session, incident, run))
    result = step(state, passed)

    if result.event == "opened":
        incident = RecordIncident(
            job=run.job, opened_at=run.started_at, opened_run_id=run.id, reason=reason(run)
        )
        session.add(incident)
        session.commit()
        return AlertDecision("fail", f"문제 구간 #{incident.id} 시작: {incident.reason}")
    if result.event == "recovered":
        incident.closed_at = now
        incident.closed_by = "recovered"
        session.commit()
        return AlertDecision(
            "success", f"문제 구간 #{incident.id} 끝: {RECOVERY_PASSES}번 연속 통과"
        )
    if result.event == "ongoing":
        progress = f"연속 통과 {result.state.passes}/{RECOVERY_PASSES}"
        return AlertDecision(
            "log",
            f"문제 구간 #{incident.id} 진행 중 (run {incident.opened_run_id}부터, "
            f"{incident.reason}). {progress}",
        )
    return AlertDecision("success", "문제 없음")


def close_on_accept(session: Session, job: str, now: datetime) -> RecordIncident | None:
    """사람이 실행을 받아들이면 열린 구간을 닫는다. 다음 통과 실행이 성공 신호를 보낸다."""
    incident = open_incident(session, job)
    if incident is not None:
        incident.closed_at = now
        incident.closed_by = "accepted"
    return incident
