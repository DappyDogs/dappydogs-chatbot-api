from typing import Protocol

from dappydogs_chatbot_api.domain.activity import RoutePage, RoutePageRequest
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal


class RouteRepository(Protocol):
    def list_for(
        self,
        principal: AuthenticatedPrincipal,
        request: RoutePageRequest,
    ) -> RoutePage: ...


class RouteSourceError(Exception):
    """Signal an unavailable route source without exposing provider details."""
