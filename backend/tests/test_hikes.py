import json
from datetime import UTC, date, datetime

import httpx
import pytest

from flowdeck.hikes import store
from flowdeck.hikes.client import NaverNewsClient
from flowdeck.hikes.extract import (
    MAKERS,
    average_rise,
    effective_date,
    extract,
    is_hike,
    match_goods,
)
from flowdeck.hikes.records import JOB, hike_source
from flowdeck.models import PriceHike, PriceProduct
from flowdeck.records.runner import run_records
from flowdeck.records.source import FetchError

PUB = "Fri, 24 Jul 2026 10:54:00 +0900"


def item(title, description, link="https://news.example/1", pub=PUB):
    return {
        "title": title,
        "description": description,
        "link": link,
        "originallink": link,
        "pubDate": pub,
    }


def test_is_hike_and_company():
    assert is_hike("농심, 다음 달 1일부터 새우깡 출고가 인상")
    assert not is_hike("라면값 내린다…농심 신라면 가격 인하")
    assert not is_hike("농심 신제품 출시")
    assert not is_hike("공정위, CJ·대상 등 5곳 가격 담합 조사…내년 2월부터 인상분 환수")
    assert extract(item("<b>농심</b> 이어 오뚜기도 가격 인상", ""))["company"] == "농심"
    row = extract(item("식품업계 가격 줄인상", "롯데칠성음료와 롯데웰푸드가 출고가를 올린다."))
    assert row["company"] == "롯데칠성음료"
    # "인상 대상은"의 대상은 회사가 아니다
    assert extract(item("가격 인상", "인상 대상은 27개 품목"))["company"] is None


def test_extract_reads_each_company_sentence():
    """2026-12-11 첫 실제 호출에서 본 기사들. 여러 회사를 다룬 기사에서 날짜와 인상률이
    다른 회사로 새지 않아야 한다."""
    pub = "Fri, 14 Aug 2026 10:00:00 +0900"
    row = extract(item(
        "파리바게뜨 25일부터 평균 5% 인상…삼립은 내달 9%대 올려",
        "파리바게뜨는 오는 25일부터 127종 가격을 평균 5.0% 인상한다. "
        "삼립도 다음 달 1일부터 빵 59종의 가격을 평균 9.4% 올릴 예정이다.",
        pub=pub,
    ))  # fmt: skip
    assert row["company"] == "파리바게뜨" and row["effective"] == "2026-08-25"
    assert row["avg_rise"] == 0.05
    # "당분간 안 올린다"는 인상 발표가 아니다
    row = extract(item(
        "하이트진로, 당분간 소주 가격 안 올린다",
        "하이트진로는 당분간 소주 출고가를 인상하지 않기로 했다고 밝혔다.",
        pub="Wed, 09 Dec 2026 10:00:00 +0900",
    ))  # fmt: skip
    assert row["company"] is None
    # 날을 밝히지 않은 "이달 중 순차 적용"은 발표일로 어림한다
    row = extract(item(
        "빙그레, 요플레·투게더 등 출고가 최대 9.7% 인상",
        "인상된 가격은 이달 중 유통채널과의 협의를 거쳐 순차적으로 적용된다.",
        pub="Tue, 01 Dec 2026 10:00:00 +0900",
    ))  # fmt: skip
    assert row["company"] == "빙그레"
    assert (row["effective"], row["effective_exact"]) == ("2026-12-01", False)


@pytest.mark.parametrize(
    ("text", "pub", "expected"),
    [
        ("8월 1일부터 평균 5.8% 인상", date(2026, 7, 24), date(2026, 8, 1)),
        ("오는 30일부터 적용", date(2026, 7, 24), date(2026, 7, 30)),
        ("오는 3일부터 인상", date(2026, 7, 24), date(2026, 8, 3)),
        ("다음 달 1일부터", date(2026, 12, 20), date(2027, 1, 1)),
        ("내달 1일부터", date(2026, 8, 25), date(2026, 9, 1)),
        ("이달 16일부터", date(2025, 5, 2), date(2025, 5, 16)),
        ("지난 17일부터 인상했다", date(2025, 3, 25), date(2025, 3, 17)),
        ("지난 28일부터 인상", date(2025, 3, 3), date(2025, 2, 28)),
        ("1월 2일부터 인상", date(2026, 12, 20), date(2027, 1, 2)),
        ("이달부터 인상", date(2026, 7, 24), (date(2026, 7, 24), False)),
        ("내년 1월부터 평균 5.2% 인상", date(2026, 12, 1), (date(2027, 1, 1), False)),
        ("가격을 올린다", date(2026, 7, 24), (None, False)),
        (
            "대형마트는 오는 30일부터, 편의점은 다음 달 1일부터",
            date(2026, 7, 16),
            date(2026, 7, 30),
        ),
        ("4월1일부터 진라면 가격을 올린다", date(2025, 3, 20), date(2025, 4, 1)),
    ],
)
def test_effective_date(text, pub, expected):
    if not isinstance(expected, tuple):
        expected = (expected, True)
    assert effective_date(text, pub) == expected


def test_average_rise():
    assert average_rise("출고가를 평균 7.2% 인상") == pytest.approx(0.072)
    assert average_rise("평균 9~10% 인상") is None or average_rise("평균 9~10%") == pytest.approx(
        0.09
    )
    assert average_rise("최대 20% 인상") is None


def test_match_goods():
    products = {
        "991": "농심 새우깡(90g)",
        "998": "농심 신라면 큰사발면(114g)",
        "1806": "농심 둥지냉면 동치미물냉면(4개입)",
        "1243": "맥심 모카골드 마일드(200개입)",
    }
    text = "농심이 새우깡 등 스낵 가격을 올린다. 봉지라면 신라면 큰사발면은 제외했다."
    assert match_goods(text, "농심", products) == ["991"]
    assert match_goods("맥심 모카골드 마일드 9% 인상", "동서식품", products) == ["1243"]


def test_extract_row():
    row = extract(
        item(
            "&quot;고유가에 원가부담&quot; <b>농심</b>, 새우깡 등 평균 5.8%↑",
            "농심은 8월 1일부터 43개 브랜드 출고가를 평균 5.8% 인상한다고 24일 밝혔다.",
        )
    )
    assert row["title"].startswith('"고유가에 원가부담" 농심')
    assert row["hike"] and row["company"] == "농심"
    assert row["effective"] == "2026-08-01"
    assert row["avg_rise"] == pytest.approx(0.058)
    assert row["published"].startswith("2026-07-24T10:54")


def test_client_and_source():
    calls = []

    def handler(request):
        calls.append(request)
        assert request.url.host == "naverapihub.apigw.ntruss.com"
        assert request.headers["X-NCP-APIGW-API-KEY-ID"] == "id"
        assert request.headers["X-NCP-APIGW-API-KEY"] == "secret"
        assert request.url.params["sort"] == "date"
        start = int(request.url.params["start"])
        items = [item("농심, 8월 1일부터 출고가 인상", "평균 5.8% 인상", link=f"https://n/{start}")]
        return httpx.Response(200, json={"items": items})

    client = NaverNewsClient(
        "id", "secret", transport=httpx.MockTransport(handler), delay_seconds=0
    )
    rows = hike_source(client).fetch()
    # 검색어 3개 × 2쪽 + 회사마다 1쪽, 같은 주소는 한 번만
    assert client.calls == 6 + len(MAKERS) == len(calls)
    assert {r["link"] for r in rows} == {"https://n/1", "https://n/101"}


def test_client_errors():
    client = NaverNewsClient(
        "id",
        "s",
        transport=httpx.MockTransport(lambda r: httpx.Response(401, text="no")),
        delay_seconds=0,
    )
    with pytest.raises(FetchError, match="401"):
        client.search("x")
    limited = NaverNewsClient(
        "id", "s", transport=httpx.MockTransport(lambda r: httpx.Response(429)), delay_seconds=0
    )
    with pytest.raises(FetchError, match="한도"):
        limited.search("x")
    capped = NaverNewsClient(
        "id",
        "s",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})),
        max_calls=1,
    )
    capped.search("x")
    with pytest.raises(FetchError, match="상한"):
        capped.search("x")


def rows_for_store():
    return [
        extract(item("CJ제일제당, 햇반 등 평균 8% 인상", "마트는 오는 30일부터 햇반 가격을 올린다.",
                     link="https://a/1", pub="Thu, 16 Jul 2026 09:00:00 +0900")),
        # 같은 발표, 편의점 적용일(8월 1일). 10일 안이라 같은 발표로 묶는다
        extract(item("햇반 오른다…CJ제일제당 8월 1일부터", "편의점 가격은 8월 1일부터 인상.",
                     link="https://a/2", pub="Fri, 17 Jul 2026 08:00:00 +0900")),
        # 인상 기사가 아님
        extract(item("CJ제일제당 신제품", "새 만두를 내놨다", link="https://a/3")),
    ]  # fmt: skip


def test_store_groups_articles(session_factory):
    with session_factory() as session:
        session.add(PriceProduct(good_id="292", name="햇반(210g)"))
        session.add(PriceProduct(good_id="1381", name="비비고 왕교자(1.12kg)"))
        session.commit()
        report = store.add_articles(session, rows_for_store())
        session.commit()
        assert (report.articles, report.new, report.updated) == (2, 1, 1)
        hike = session.query(PriceHike).one()
        assert hike.company == "CJ제일제당"
        assert hike.effective_date == date(2026, 7, 30)
        assert hike.announced_date == date(2026, 7, 16)
        assert hike.good_ids == ["292"] and len(hike.links) == 2
        # 같은 기사를 다시 넣어도 늘지 않는다
        again = store.add_articles(session, rows_for_store())
        assert (again.new, again.updated) == (0, 0)


def test_run_then_sync_and_import(session_factory, tmp_path):
    rows = rows_for_store()
    from flowdeck.records.source import Field, RecordSource

    source = RecordSource(
        job=JOB, key="id", fields=(Field("id"), Field("title")), fetch=lambda: rows
    )
    run = run_records(session_factory, source, now=lambda: datetime(2026, 7, 17, tzinfo=UTC))
    with session_factory() as session:
        report = store.sync_run(session, session.merge(run))
        assert report.new == 1
        csv_path = tmp_path / "events.csv"
        csv_path.write_text(
            "event,company,announced,effective,avg_rise,scope,good_ids,note,source\n"
            "15,농심,2026-07-24,2026-07-30,0.058,용기라면·스낵,991;998,,https://x\n"
            "13,CJ제일제당,2026-07-16,2026-07-30,0.08,햇반,292,,https://y\n",
            encoding="utf-8",
        )
        # CJ제일제당은 기사로 이미 들어 있어 건너뛴다
        assert store.import_csv(session, csv_path) == 1
        listed = store.recent(session, date(2026, 7, 1))
        # 같은 시행일 안의 회사 순서는 DB 정렬 규칙에 따라 다르다
        got = {(h.company, h.origin) for h in listed}
        assert got == {("CJ제일제당", "news"), ("농심", "manual")}
        nongshim = next(h for h in listed if h.company == "농심")
        assert json.dumps(nongshim.good_ids) == '["991", "998"]'
