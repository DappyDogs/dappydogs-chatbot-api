import logging
from datetime import date

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from dappydogs_chatbot_api.api.authentication import Principal
from dappydogs_chatbot_api.application.metrics import (
    MAX_METRICS_PERIOD_DAYS,
    DailyMetrics,
    MetricsStore,
    PeriodMetrics,
    metrics_subject,
    summarize_metrics_period,
)

_LOG = logging.getLogger(__name__)


class DailyMetricsQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(strict=True, min_length=1, max_length=128, pattern=r"^\S+$")
    start: date
    end: date


def build_metrics_router(
    store: MetricsStore, operators: frozenset[str], *, subject_key: bytes
) -> APIRouter:
    if not operators or any(not uid.strip() for uid in operators):
        raise ValueError("An explicit metrics operator allowlist is required")
    metrics_subject(subject_key, "")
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
                store.read_daily(
                    metrics_subject(subject_key, query.user_id), query.start, query.end
                ),
                key=lambda item: item.day,
            )
        except Exception:
            _LOG.warning("chatbot_metrics_read_failed")
            raise HTTPException(status_code=503, detail="Metrics unavailable") from None
        _LOG.info("chatbot_metrics_read_allowed")
        response.headers["Cache-Control"] = "no-store"
        return result

    @router.post("/v1/metrics/period/query", response_model=PeriodMetrics)
    def read_period(
        principal: Principal,
        query: DailyMetricsQuery,
        response: Response,
    ) -> PeriodMetrics:
        if principal.uid not in operators:
            raise HTTPException(status_code=403, detail="Metrics access denied")
        if not 1 <= (query.end - query.start).days <= MAX_METRICS_PERIOD_DAYS:
            raise HTTPException(status_code=422, detail="Invalid metrics period")
        try:
            result = summarize_metrics_period(
                store.read_daily(
                    metrics_subject(subject_key, query.user_id), query.start, query.end
                ),
                query.start,
                query.end,
            )
        except Exception:
            _LOG.warning("chatbot_metrics_read_failed")
            raise HTTPException(status_code=503, detail="Metrics unavailable") from None
        _LOG.info("chatbot_metrics_read_allowed")
        response.headers["Cache-Control"] = "no-store"
        return result

    return router
