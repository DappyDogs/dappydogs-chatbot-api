import logging
from datetime import date

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from dappydogs_chatbot_api.api.authentication import Principal
from dappydogs_chatbot_api.application.metrics import DailyMetrics, MetricsStore

_LOG = logging.getLogger(__name__)


class DailyMetricsQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str = Field(pattern=r"^[a-f0-9]{64}$")
    start: date
    end: date


def build_metrics_router(store: MetricsStore, operators: frozenset[str]) -> APIRouter:
    if not operators or any(not uid.strip() for uid in operators):
        raise ValueError("An explicit metrics operator allowlist is required")
    router = APIRouter()

    @router.post("/v1/metrics/daily/query", response_model=list[DailyMetrics])
    def read_metrics(
        principal: Principal,
        query: DailyMetricsQuery,
        response: Response,
    ) -> list[DailyMetrics]:
        if principal.uid not in operators:
            raise HTTPException(status_code=403, detail="Metrics access denied")
        if not 1 <= (query.end - query.start).days <= 31:
            raise HTTPException(status_code=422, detail="Expected a period of 1 to 31 days")
        try:
            result = sorted(
                store.read_daily(query.subject, query.start, query.end), key=lambda item: item.day
            )
        except Exception:
            _LOG.warning("chatbot_metrics_read_failed")
            raise HTTPException(status_code=503, detail="Metrics unavailable") from None
        _LOG.info("chatbot_metrics_read_allowed")
        response.headers["Cache-Control"] = "no-store"
        return result

    return router
