"""Tests for GET /campaigns/{id}/metrics. They need the database up and migrated; otherwise they skip.

Test data (all inside a rolled-back transaction):

  campaign A, one ad group, two ads
    11-01  ad1: 1000 impressions, 20 clicks, $12.50, 2 orders,  $60 sales
    11-01  ad2: 3000 impressions, 30 clicks,  $7.50, 1 order,   $40 sales
    11-02  ad1: 2000 impressions, 50 clicks, $30.00, 4 orders, $100 sales
    11-03  ad1:  500 impressions,  5 clicks,  $5.00, 0 orders,   $0 sales   (outside the test range)
  campaign B: one huge row on 11-01 that must never leak into campaign A
"""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import get_session
from app.main import app
from app.metrics import get_campaign_metrics
from app.models import Ad, AdGroup, Advertiser, Campaign, DailyMetrics, TargetingType


def _campaign(session, advertiser, name, asins):
    """A campaign with one ad group and one ad per ASIN. Returns (campaign, [ads])."""
    campaign = Campaign(
        advertiser_id=advertiser.id,
        name=name,
        targeting_type=TargetingType.AUTO,
        daily_budget=Decimal("50.00"),
    )
    session.add(campaign)
    session.flush()  # sends the INSERT now, so campaign.id is filled in
    ad_group = AdGroup(campaign_id=campaign.id, name=f"{name} group", default_bid=Decimal("0.75"))
    session.add(ad_group)
    session.flush()
    ads = [Ad(ad_group_id=ad_group.id, asin=asin) for asin in asins]
    session.add_all(ads)
    session.flush()
    return campaign, ads


def _row(ad, day, impressions, clicks, spend, orders, sales):
    # keyword_id=None: an AUTO-targeting ad has no keyword.
    return DailyMetrics(
        ad_id=ad.id,
        keyword_id=None,
        metric_date=day,
        impressions=impressions,
        clicks=clicks,
        spend=Decimal(spend),
        orders=orders,
        sales=Decimal(sales),
    )


@pytest.fixture
def seeded(session):
    advertiser = Advertiser(name="Acme")
    session.add(advertiser)
    session.flush()
    campaign_a, (ad1, ad2) = _campaign(session, advertiser, "A", ["B000000001", "B000000002"])
    campaign_b, (ad_b,) = _campaign(session, advertiser, "B", ["B000000003"])
    session.add_all(
        [
            _row(ad1, date(2026, 11, 1), 1000, 20, "12.50", 2, "60.00"),
            _row(ad2, date(2026, 11, 1), 3000, 30, "7.50", 1, "40.00"),
            _row(ad1, date(2026, 11, 2), 2000, 50, "30.00", 4, "100.00"),
            _row(ad1, date(2026, 11, 3), 500, 5, "5.00", 0, "0.00"),
            _row(ad_b, date(2026, 11, 1), 900000, 9000, "999.00", 99, "9999.00"),
        ]
    )
    session.flush()
    return campaign_a


@pytest.fixture
def client(session):
    # Make the route use the test session (rolled back at the end) instead of a real one.
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_normal_range_matches_hand_math(session, seeded):
    m = get_campaign_metrics(session, seeded.id, date(2026, 11, 1), date(2026, 11, 2))

    assert (m.impressions, m.clicks, m.orders) == (6000, 100, 7)
    assert (m.spend, m.sales) == (Decimal("50.00"), Decimal("200.00"))
    assert m.cpc == Decimal("0.50")  # 50 / 100
    assert m.roas == Decimal("4.00")  # 200 / 50
    # Sum first, then divide: 100 / 6000. Averaging the daily CTRs (1.25% and 2.5%) would give 1.875%.
    assert m.ctr == Decimal("0.0167")


def test_route_returns_the_same_numbers(client, seeded):
    r = client.get(f"/campaigns/{seeded.id}/metrics", params={"from": "2026-11-01", "to": "2026-11-02"})

    assert r.status_code == 200
    body = r.json()
    assert body["campaign_id"] == seeded.id
    assert (body["impressions"], body["clicks"], body["orders"]) == (6000, 100, 7)
    # Decimal may arrive as a string or a number in JSON, so go through str().
    assert Decimal(str(body["roas"])) == Decimal("4.00")
    assert Decimal(str(body["cpc"])) == Decimal("0.50")


def test_zero_clicks_gives_null_cpc_not_a_crash(session, seeded):
    # 11-03 has clicks, so use a day with none: add a row with zero clicks and zero spend.
    ad = session.scalars(select(Ad).join(AdGroup).where(AdGroup.campaign_id == seeded.id)).first()
    session.add(_row(ad, date(2026, 11, 10), 500, 0, "0.00", 0, "0.00"))
    session.flush()

    m = get_campaign_metrics(session, seeded.id, date(2026, 11, 10), date(2026, 11, 10))

    assert m.impressions == 500 and m.clicks == 0
    assert m.ctr == Decimal("0.0000")  # a real zero: 500 views, none clicked
    assert m.cpc is None  # spend / 0 cannot be computed
    assert m.roas is None  # sales / 0 cannot be computed


def test_range_with_no_rows_is_zero_counts_and_null_ratios(session, seeded):
    m = get_campaign_metrics(session, seeded.id, date(2027, 1, 1), date(2027, 1, 31))

    assert (m.impressions, m.clicks, m.orders) == (0, 0, 0)
    assert (m.spend, m.sales) == (0, 0)
    assert m.ctr is None and m.cpc is None and m.roas is None


def test_unknown_campaign_is_404(client):
    r = client.get("/campaigns/999999999/metrics", params={"from": "2026-11-01", "to": "2026-11-02"})

    assert r.status_code == 404


def test_from_after_to_is_422(client, seeded):
    r = client.get(f"/campaigns/{seeded.id}/metrics", params={"from": "2026-11-05", "to": "2026-11-01"})

    assert r.status_code == 422
