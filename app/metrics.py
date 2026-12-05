"""Campaign metrics: sum the daily rows first, then divide once."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Ad, AdGroup, DailyMetrics
from app.schemas import CampaignMetrics


def _ratio(numerator: Decimal | int, denominator: Decimal | int, places: str) -> Decimal | None:
    """numerator / denominator rounded to `places`, or None when the denominator is 0."""
    if denominator == 0:
        return None
    value = Decimal(numerator) / Decimal(denominator)
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def get_campaign_metrics(
    session: Session, campaign_id: int, date_from: date, date_to: date
) -> CampaignMetrics:
    """Totals and ratios for one campaign over [date_from, date_to], both days included.

    Path: daily_metrics -> ad -> ad_group -> campaign. There is no GROUP BY, so SQL always
    returns exactly one row. COALESCE turns the NULL that SUM gives on zero rows into 0.
    """
    stmt = (
        select(
            func.coalesce(func.sum(DailyMetrics.impressions), 0),
            func.coalesce(func.sum(DailyMetrics.clicks), 0),
            func.coalesce(func.sum(DailyMetrics.orders), 0),
            func.coalesce(func.sum(DailyMetrics.spend), 0),
            func.coalesce(func.sum(DailyMetrics.sales), 0),
        )
        .join(Ad, Ad.id == DailyMetrics.ad_id)
        .join(AdGroup, AdGroup.id == Ad.ad_group_id)
        .where(
            AdGroup.campaign_id == campaign_id,
            DailyMetrics.metric_date.between(date_from, date_to),
        )
    )
    impressions, clicks, orders, spend, sales = session.execute(stmt).one()
    # Postgres returns SUM(BIGINT) as NUMERIC, so convert the counts back to int.
    impressions, clicks, orders = int(impressions), int(clicks), int(orders)
    return CampaignMetrics(
        campaign_id=campaign_id,
        date_from=date_from,
        date_to=date_to,
        impressions=impressions,
        clicks=clicks,
        orders=orders,
        spend=spend,
        sales=sales,
        ctr=_ratio(clicks, impressions, "0.0001"),
        cpc=_ratio(spend, clicks, "0.01"),
        roas=_ratio(sales, spend, "0.01"),
    )
