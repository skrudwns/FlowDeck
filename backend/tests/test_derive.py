import pytest

from flowdeck.chamgagyeok.derive import regular_price, unit_label, unit_price


def test_unit_price():
    assert unit_price(3980, 600, "G", 100, "G") == pytest.approx(663.33, abs=0.01)
    assert unit_price(2000, 1, "KG", 100, "G") == pytest.approx(200)
    assert unit_price(3000, 1.5, "L", 100, "ML") == pytest.approx(200)
    assert unit_price(5000, 10, "EA", 1, "EA") == 500
    assert unit_price(1000, 500, "G", 100, "ML") is None  # 단위가 맞지 않음
    assert unit_price(1000, None, "G", 100, "G") is None


def test_unit_label():
    assert unit_label(100, "G") == "100g당"
    assert unit_label(1, "EA") == "개당"
    assert unit_label(10, "ME") == "10매당"
    assert unit_label(None, "G") is None


def test_regular_price():
    # 세일 표기 Y는 빼고 가장 흔한 값
    assert regular_price([(5000, False), (4000, True), (5000, None), (4500, False)]) == 5000
    # 같은 횟수면 더 최근 값
    assert regular_price([(5000, False), (4800, False), (5000, None), (4800, None)]) == 4800
    # 최근 6번만 본다
    old = [(9000, False)] * 5
    assert regular_price(old + [(5000, False)] * 3 + [(4000, True)] * 3) == 5000
    # 세일이 아닌 관측이 3번보다 적으면 모름
    assert regular_price([(5000, False), (4000, True), (5000, None)]) is None
