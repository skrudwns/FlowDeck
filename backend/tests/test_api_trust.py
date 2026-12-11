from datetime import date, timedelta

from flowdeck.brief.catalog import CATALOG
from flowdeck.models import BriefClaim, InsightChange


def test_insights_list(api):
    res = api.get("/insights")
    assert res.status_code == 200
    by = {i["key"]: i for i in res.json()}
    assert set(by) == set(CATALOG)
    assert by["confirmed"]["label"] == "검증된 예측" and by["confirmed"]["rate"] == 0.847
    assert by["confirmed"]["monitor"] == "채점 전"
    assert by["lowest_chain"]["label"] == "관측" and by["lowest_chain"]["monitor"] is None


def test_evidence_card(api):
    res = api.get("/insights/confirmed/evidence")
    assert res.status_code == 200
    data = res.json()
    fields = [r["field"] for r in data["rows"]]
    assert fields[:4] == ["무엇에 답하나", "종류", "어떻게 쟀나", "잰 자료"]
    rows = {r["field"]: r["value"] for r in data["rows"]}
    assert "10번 중 8~9번" in rows["얼마나 맞았나"]
    assert rows["규칙을 언제 정했나"].startswith("사전 등록")
    assert "다중 검정" in rows["같이 시험한 것"]
    assert rows["실제로는"] == "채점한 브리프가 아직 없다" and rows["바뀐 기록"] == "없음"
    assert data["limits"] and data["source"]
    assert api.get("/insights/nope/evidence").status_code == 404


def test_trust_overview(api, session_factory):
    days = [date(2025, 1, 3) + timedelta(days=14 * i) for i in range(3)]
    with session_factory() as session:
        for day in days:
            for j in range(4):
                session.add(
                    BriefClaim(
                        survey_date=day, good_id=f"g{j}", kind="confirmed", chains="이마트",
                        scored_date=day + timedelta(days=14), hit=j < 3, stated_rate=0.847,
                    )
                )  # fmt: skip
        session.add(
            InsightChange(
                insight="confirmed", field="status", old="정상", new="주의", reason="시험"
            )
        )
        session.commit()
    data = api.get("/trust").json()
    assert data["fdr_q"] == 0.1 and data["fdr_family"] == 15 and data["fdr_passed"] == 14
    assert sum(data["totals"].values()) == len(data["signals"])
    d1 = next(s for s in data["signals"] if s["id"] == "AN-0010:D1")
    assert d1["multiple_testing"] == "못 넘음"
    assert next(s for s in data["signals"] if s["id"] == "AN-0008:C1")["multiple_testing"] is None
    assert any(a["status"] == "사전 등록" for a in data["analyses"])
    live = next(r for r in data["live"] if r["kind"] == "confirmed")
    assert (live["briefs"], live["judged"], live["hits"]) == (3, 12, 9)
    assert live["interval"] is None and live["sequence"] is not None
    # 바뀐 기록이 있으면 상태는 그 기록을 따른다 (감시가 다시 남기기 전까지)
    assert data["changes"][0]["new"] == "주의"
