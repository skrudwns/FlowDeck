"""사람이 격리된 실행을 확인하고 받아들이기. 규칙과 이유는 docs/adr/0016.

사이트가 정상적으로 바뀌어 건수가 달라졌으면(AN-0006, 다나와 11-03 개편 뒤 판매처 행 수) 통과한
실행만으로 잡은 기준은 바뀌지 않아 매시 걸린다. 받아들인 실행은 통과로 치고, 그 실행부터 기준을
새로 잡는다. 바꾼 것은 audit_log에 남긴다.
"""

from datetime import datetime

from sqlalchemy.orm import Session

from flowdeck.control import ControlError
from flowdeck.models import AuditLog, RecordRun
from flowdeck.records.alerts import close_on_accept


def accept_run(session: Session, run_id: int, actor: str, now: datetime) -> RecordRun:
    run = session.get(RecordRun, run_id)
    if run is None:
        raise ControlError(f"없는 실행: {run_id}", status=404)
    if run.verdict != "quarantined":
        raise ControlError(f"격리된 실행만 받아들인다. run {run_id}: {run.status}, {run.verdict}")
    run.verdict = "accepted"
    failed = [c["name"] for c in run.checks or [] if not c["passed"]]
    session.add(
        AuditLog(
            at=now,
            actor=actor,
            action="record_run_accepted",
            target=f"{run.job} run {run.id}",
            detail=f"{run.record_count}건, 걸린 점검: {', '.join(failed)}. 이 실행부터 건수 기준",
        )
    )
    # 열린 문제 구간을 닫는다. 다음 통과 실행이 성공 신호를 보낸다 (ADR-0016)
    close_on_accept(session, run.job, now)
    session.commit()
    return run
