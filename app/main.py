from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_session
from app.metrics import get_campaign_metrics
from app.models import Campaign
from app.schemas import CampaignMetrics

app = FastAPI(title="ads-platform")


@app.get("/health")
def health():
    return {"status": "ok"}


# A plain `def`, not `async def`: the database driver is synchronous, and FastAPI runs a
# sync route in a thread pool. A sync query inside `async def` would block the whole server.
@app.get("/campaigns/{campaign_id}/metrics", response_model=CampaignMetrics)
def campaign_metrics(
    campaign_id: int,
    # `from` is a reserved word in Python, so the parameter is date_from and the URL says ?from=
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    session: Session = Depends(get_session),
):
    if date_from > date_to:
        raise HTTPException(status_code=422, detail="from must be on or before to")
    if session.get(Campaign, campaign_id) is None:
        raise HTTPException(status_code=404, detail="campaign not found")
    return get_campaign_metrics(session, campaign_id, date_from, date_to)
