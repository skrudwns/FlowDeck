"""신뢰도 확인: 카드 목록의 숫자가 사전 등록된 분석에서 왔는지 본다 (ADR-0025 3절).

- 대장 파일(`docs/analysis/LEDGER.md`)이 노트와 git 이력에서 새로 만든 것과 같다.
- 예측마다 대장의 신호가 있고, 등급과 숫자(적중률, 구간, 기준선, 판정 수, 조사일 수)가 같다.
- 검증된 예측의 분석은 "사전 등록" 상태다. 결과를 보고 규칙을 고친 분석은 검증됨이 될 수 없다.
- 검증된 예측은 대장 전체 다중 검정(Benjamini-Hochberg, q = 0.10)을 넘는다(ADR-0025 4절).
- 모든 인사이트에 근거 카드 칸(무엇에 답하나, 어떻게 쟀나, 언제 틀리나, 자료)이 있다.

CI가 pytest로 돌린다(tests/test_trust.py). git 이력 전체가 있어야 한다.
"""

import re
from pathlib import Path

from flowdeck.brief.catalog import CATALOG, DATA_SOURCES, Insight
from flowdeck.trust.ledger import (
    LEDGER_JSON_PATH,
    LEDGER_PATH,
    LedgerError,
    fdr,
    load_ledger,
    render,
    signals_by_id,
    to_json,
)

GRADE_WORDS = {"verified": "검증됨", "weak": "근거 약함"}
_PCT = re.compile(r"^(-?\d+(?:\.\d+)?)%$")
_RANGE = re.compile(r"^(-?\d+(?:\.\d+)?)~(-?\d+(?:\.\d+)?)%$")


def parse_pct(text: str) -> float | None:
    """ "70%" → 0.7. "70%, 30건 이상"처럼 뒤에 조건이 붙으면 앞의 비율만 읽는다."""
    m = _PCT.match(text.split(",")[0].strip())
    return float(m.group(1)) / 100 if m else None


def parse_range(text: str) -> tuple[float, float] | None:
    m = _RANGE.match(text.strip())
    return (float(m.group(1)) / 100, float(m.group(2)) / 100) if m else None


_PP_RANGE = re.compile(r"^([+-]?\d+(?:\.\d+)?)~([+-]?\d+(?:\.\d+)?)%p$")


def parse_pp_range(text: str) -> tuple[float, float] | None:
    """차이 구간 "+6.3~+9.6%p" → (0.063, 0.096)."""
    m = _PP_RANGE.match(text.strip().replace("−", "-"))
    return (float(m.group(1)) / 100, float(m.group(2)) / 100) if m else None


def parse_count(text: str) -> int | None:
    digits = text.replace(",", "").strip()
    return int(digits) if digits.isdigit() else None


def _close(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and abs(a - b) < 0.0005


def check(root: Path, catalog: dict[str, Insight] = CATALOG) -> list[str]:
    try:
        notes = load_ledger(root)
    except LedgerError as e:
        return [str(e)]
    problems = []
    ledger_file = root / LEDGER_PATH
    if not ledger_file.exists() or ledger_file.read_text() != render(notes):
        problems.append(
            f"{LEDGER_PATH}가 노트·git 이력과 다르다. 노트를 커밋한 뒤 "
            "`flowdeck trust ledger --write`로 다시 만들어 커밋한다"
        )
    json_file = root / LEDGER_JSON_PATH
    if not json_file.exists() or json_file.read_text() != to_json(notes):
        problems.append(
            f"{LEDGER_JSON_PATH}가 노트·git 이력과 다르다. "
            "`flowdeck trust ledger --write`로 다시 만들어 커밋한다"
        )
    by_id = signals_by_id(notes)
    _, passed = fdr(notes)
    for key, insight in catalog.items():
        where = f"카드 {key}"
        for name in ("question", "rule", "period"):
            if not getattr(insight, name):
                problems.append(f"{where}: {name}가 비었다")
        if not insight.limits:
            problems.append(f"{where}: 언제 틀리나(limits)가 비었다")
        for source in insight.data:
            if source not in DATA_SOURCES:
                problems.append(f"{where}: 모르는 자료 {source}")
        if insight.kind != "prediction":
            continue
        if insight.signal not in by_id:
            problems.append(f"{where}: 대장에 신호 {insight.signal}가 없다")
            continue
        signal, note = by_id[insight.signal]
        if GRADE_WORDS.get(insight.grade) != signal.grade:
            problems.append(f"{where}: 등급 {insight.grade} ≠ 대장 {signal.grade}")
        if not _close(insight.rate, parse_pct(signal.rate)):
            problems.append(f"{where}: 적중률 {insight.rate} ≠ 대장 {signal.rate}")
        if not _close(insight.baseline, parse_pct(signal.baseline)):
            problems.append(f"{where}: 기준선 {insight.baseline} ≠ 대장 {signal.baseline}")
        interval = parse_range(signal.interval)
        if insight.low is None:
            if interval is not None:
                problems.append(f"{where}: 대장에는 구간 {signal.interval}가 있다")
        elif not (
            interval and _close(insight.low, interval[0]) and _close(insight.high, interval[1])
        ):
            problems.append(f"{where}: 구간 {insight.low}~{insight.high} ≠ 대장 {signal.interval}")
        if insight.judged != parse_count(signal.judged):
            problems.append(f"{where}: 판정 수 {insight.judged} ≠ 대장 {signal.judged}")
        if insight.dates != parse_count(signal.units):
            problems.append(f"{where}: 조사일 수 {insight.dates} ≠ 대장 {signal.units}")
        if insight.grade == "verified" and insight.signal not in passed:
            problems.append(f"{where}: 검증됨인데 다중 검정(BH)을 넘지 못했다")
        if insight.grade == "verified" and note.status != "사전 등록":
            problems.append(f"{where}: 검증됨인데 분석 {note.analysis}가 {note.status} 상태다")
    return problems
