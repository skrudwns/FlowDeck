from flowdeck.brief.catalog import CATALOG, PURPOSES


def test_catalog_rules():
    for insight in CATALOG.values():
        assert insight.answers and set(insight.answers) <= set(PURPOSES)
        if insight.kind == "observation":
            assert insight.rate is None and insight.label == "관측"
            continue
        assert insight.kind == "prediction"
        assert insight.grade in ("verified", "weak")
        if insight.grade == "verified":
            # 검증됨은 구간이 있고 단순 규칙보다 낫다 (AN-0010)
            assert insight.low is not None and insight.rate > insight.baseline
        if insight.baseline >= insight.rate:
            assert insight.observation_only


def test_evidence_text():
    assert (
        CATALOG["confirmed"]
        .evidence()
        .startswith("지난 2년 자료로 되짚어 보면 다음 조사에도 84.7%")
    )
    assert CATALOG["rise_kept"].evidence().startswith("근거 약함(판정 62건, 조사일 1개)")
    assert "구간" not in CATALOG["rise_kept"].evidence()
    assert CATALOG["lowest_chain"].evidence().startswith("관측 사실")


def test_tie_condition_is_stated():
    # 공동 1위를 맞음으로 치는 카드는 근거 한 줄에 그 조건과 비중을 적는다 (AN-0014)
    text = CATALOG["confirmed"].evidence()
    assert "가장 싸거나 같은 값이면 맞음으로 쳤다" in text
    assert "맞은 것의 30%는 공동 1위였고, 빼면 59.7%(단순 규칙 50.4%)" in text
    for insight in CATALOG.values():
        if "공동 1위 인정" in insight.rule:
            assert insight.tie_share is not None, insight.key
            assert insight.strict_rate < insight.rate
            assert insight.strict_baseline < insight.baseline


def test_blind_holdout_is_stated():
    # 처음 보는 기간의 적중률을 근거에 적는다. 말하는 숫자가 그 구간 밖이면 구간과 방향도 (AN-0015)
    inside = CATALOG["confirmed"].evidence()
    assert "규칙을 정할 때 보지 않은 2021-01 ~ 2024-10 자료" in inside
    assert inside.endswith("85.1%가 맞았다")
    outside = CATALOG["current"].evidence()
    assert "79.7%(95% 구간 78.0%~81.2%)로 앞의 적중률보다 높았다" in outside
    for insight in CATALOG.values():
        if insight.blind_rate is None:
            continue
        assert insight.blind_low <= insight.blind_rate <= insight.blind_high, insight.key
        if not insight.blind_outside:
            assert insight.blind_low <= insight.rate <= insight.blind_high, insight.key
