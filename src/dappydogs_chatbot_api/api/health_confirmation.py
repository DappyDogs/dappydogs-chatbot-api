from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from dappydogs_chatbot_api.api.authentication import Principal
from dappydogs_chatbot_api.api.errors import error_response
from dappydogs_chatbot_api.application.confirm_health import (
    ConfirmHealth,
    ConfirmHealthCommand,
    HealthConfirmation,
)
from dappydogs_chatbot_api.application.pending_health import ProposalError, ProposalErrorCode


def build_health_confirmation_router(confirmer: ConfirmHealth) -> APIRouter:
    router = APIRouter()

    @router.post("/v1/health-records/confirm", response_model=HealthConfirmation)
    def confirm(
        request: Request,
        command: ConfirmHealthCommand,
        principal: Principal,
    ) -> HealthConfirmation | JSONResponse:
        try:
            return confirmer.confirm(principal, command)
        except ProposalError as error:
            status, message = {
                ProposalErrorCode.NOT_FOUND: (404, "Proposal not found."),
                ProposalErrorCode.EXPIRED: (410, "Proposal expired."),
                ProposalErrorCode.SOURCE_UNAVAILABLE: (
                    503,
                    "Confirmation unavailable. Retry with the same key.",
                ),
            }.get(error.code, (409, "Proposal cannot be confirmed."))
            return error_response(
                request, status_code=status, code=error.code.value, message=message
            )

    return router
