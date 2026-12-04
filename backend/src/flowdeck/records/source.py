"""레코드 수집 작업이 넘기는 것."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Row = dict[str, Any]


class FetchError(Exception):
    """페이지를 받았지만 더 진행할 수 없을 때 (예: 200이 아닌 응답). 실행은 실패로 끝난다."""


@dataclass(frozen=True)
class Field:
    name: str
    # 필수 필드는 빈 값 비율을 점검한다
    required: bool = True


@dataclass(frozen=True)
class RecordSource:
    job: str
    # 레코드를 구분하는 필드. records.key에 저장한다
    key: str
    fields: tuple[Field, ...]
    # 레코드 목록을 돌려준다. 구조가 바뀌어 못 읽은 값은 None으로 두고 예외를 던지지 않는다.
    # 믿을 수 있는지는 데이터 점검이 정한다. 차단(Blocked), robots.txt, HTTP 오류는 예외로 던진다
    fetch: Callable[[], list[Row]]
