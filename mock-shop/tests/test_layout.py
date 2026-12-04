from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from mock_shop.app import create_app
from mock_shop.layout import (
    LIST_ITEM_RENAMED,
    NEXT_RENAMED,
    PRICE_RENAMED,
    RATE_LIMITED,
    RULES,
    changes_at,
)

START = datetime(2026, 11, 1, tzinfo=UTC)
HOURS = [START + timedelta(hours=h) for h in range(24 * 7 * 12)]


def first_hour_with(rule):
    return next(at for at in HOURS if changes_at(at) == (rule,))


def first_normal_hour():
    return next(at for at in HOURS if not changes_at(at))


def list_page(at, layout_changes=True, page=1):
    with TestClient(create_app(now=lambda: at, layout_changes=layout_changes)) as client:
        return client.get(f"/products?page={page}")


def test_changes_depend_only_on_time():
    assert [changes_at(at) for at in HOURS[:48]] == [changes_at(at) for at in HOURS[:48]]


def test_every_rule_happens_in_twelve_weeks():
    seen = {rule for at in HOURS for rule in changes_at(at)}
    assert seen == set(RULES)


def test_rules_are_off_by_default():
    at = first_hour_with(LIST_ITEM_RENAMED)
    assert list_page(at, layout_changes=False).text.count('class="product-item"') == 5


def test_normal_hour_keeps_structure():
    html = list_page(first_normal_hour()).text
    assert html.count('class="product-item"') == 5
    assert html.count('class="lowest-price"') == 5
    assert 'class="next"' in html


def test_list_item_renamed():
    html = list_page(first_hour_with(LIST_ITEM_RENAMED)).text
    assert 'class="product-item"' not in html
    assert html.count('class="product-card"') == 5


def test_price_renamed():
    html = list_page(first_hour_with(PRICE_RENAMED)).text
    assert html.count('class="product-item"') == 5
    assert 'class="lowest-price"' not in html
    assert html.count('class="from-price"') == 5


def test_next_renamed():
    html = list_page(first_hour_with(NEXT_RENAMED)).text
    assert 'class="next"' not in html
    assert 'class="more" href="/products?page=2"' in html


def test_rate_limited_list_and_product_pages():
    at = first_hour_with(RATE_LIMITED)
    with TestClient(create_app(now=lambda: at, layout_changes=True)) as client:
        assert client.get("/products").status_code == 429
        assert client.get("/products/p01").status_code == 429
        assert client.get("/robots.txt").status_code == 200
