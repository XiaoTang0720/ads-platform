"""Response shapes for the API. Pydantic checks and documents them."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class CampaignMetrics(BaseModel):
    campaign_id: int
    date_from: date
    date_to: date
    # Raw counts: these add up across days, ratios do not.
    impressions: int
    clicks: int
    orders: int
    spend: Decimal
    sales: Decimal
    # Ratios. None means "cannot be computed" (the denominator is 0), which is not the same as 0.
    ctr: Decimal | None  # clicks / impressions
    cpc: Decimal | None  # spend / clicks
    roas: Decimal | None  # sales / spend
