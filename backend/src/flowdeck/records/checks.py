"""데이터 점검. 기준과 이유는 docs/adr/0015-record-jobs-and-data-checks.md.

사이트 구조가 바뀌면 수집기는 오류 없이 빈 값이나 일부 항목만 돌려줄 수 있다. 실행 성공 여부만
보면 이런 결과가 그대로 쌓인다. 결과 자체를 보고 믿을지 정한다.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

from flowdeck.records.source import Field, Row

# 건수 비교에 쓰는 최근 통과 실행 수와, 비교를 시작하는 최소 실행 수
HISTORY_RUNS = 24
MIN_HISTORY = 3
# 처음 값 (ADR-0015). AN-0006: 다나와 판매처 행 수에서 80%는 정상으로 센 1.38%에 걸렸고
# 모두 11-03 개편 뒤였다. 그대로 둔다
MIN_COUNT_RATIO = 0.8
MAX_EMPTY_RATIO = 0.2


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    message: str

    def as_dict(self) -> dict[str, object]:
        return {"name": self.name, "passed": self.passed, "message": self.message}


def check_count(count: int, history: Sequence[int]) -> CheckResult:
    """history: 최근 통과 실행의 레코드 수."""
    if count == 0:
        return CheckResult("count", False, "레코드가 0건")
    if len(history) < MIN_HISTORY:
        return CheckResult(
            "count", True, f"{count}건. 통과 실행이 {len(history)}번이라 비교하지 않음"
        )
    usual = median(history)
    floor = usual * MIN_COUNT_RATIO
    message = f"{count}건, 최근 {len(history)}번 중앙값 {usual:g}건"
    if count < floor:
        return CheckResult("count", False, f"{message}의 {MIN_COUNT_RATIO:.0%} 미만")
    return CheckResult("count", True, message)


def is_empty(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def check_required(rows: Sequence[Row], fields: Sequence[Field]) -> list[CheckResult]:
    if not rows:
        # 0건은 건수 점검이 잡는다
        return []
    results = []
    for field in fields:
        if not field.required:
            continue
        empty = sum(is_empty(row.get(field.name)) for row in rows)
        ratio = empty / len(rows)
        message = f"{field.name} 빈 값 {empty}/{len(rows)}"
        results.append(CheckResult(f"empty:{field.name}", ratio <= MAX_EMPTY_RATIO, message))
    return results


def run_checks(
    rows: Sequence[Row], fields: Sequence[Field], history: Sequence[int]
) -> list[CheckResult]:
    return [check_count(len(rows), history), *check_required(rows, fields)]
