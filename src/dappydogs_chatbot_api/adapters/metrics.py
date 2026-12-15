from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from google.api_core.exceptions import AlreadyExists
from google.cloud.firestore import SERVER_TIMESTAMP, Client, DocumentReference
from google.cloud.firestore_v1.base_query import FieldFilter

from dappydogs_chatbot_api.application.metrics import DailyMetrics, TurnEvent, valid_subject


class FirestoreMetricsStore:
    def __init__(
        self, client: Client, *, event_retention_days: int, timeout_seconds: float = 3
    ) -> None:
        if not 1 <= event_retention_days <= 365 or not 0 < timeout_seconds <= 10:
            raise ValueError("Invalid metrics retention or timeout")
        self._client = client
        self._events = client.collection("chatbotTelemetryEvents")
        self._daily = client.collection("chatbotMetricsDaily")
        self._retention = timedelta(days=event_retention_days)
        self._timeout = timeout_seconds

    def emit(self, event: TurnEvent) -> None:
        data: dict[str, Any] = event.model_dump(mode="json")
        data["createdAt"] = SERVER_TIMESTAMP
        data["expiresAt"] = datetime.now(UTC) + self._retention
        try:
            self._events.document(event.event_id).create(data, retry=None, timeout=self._timeout)
        except AlreadyExists:
            return

    def events_for(self, day: date) -> Iterable[TurnEvent]:
        query = self._events.where(filter=FieldFilter("day", "==", day.isoformat()))
        for snapshot in query.stream(retry=None, timeout=self._timeout):
            data = snapshot.to_dict() or {}
            data.pop("createdAt", None)
            data.pop("expiresAt", None)
            data["capabilities"] = tuple(data.get("capabilities", []))
            yield TurnEvent.model_validate(data)

    def save_daily(self, subject: str, daily: DailyMetrics) -> None:
        self._document(subject, date.fromisoformat(daily.day)).set(
            daily.model_dump(mode="json"), retry=None, timeout=self._timeout
        )

    def read_daily(self, subject: str, start: date, end: date) -> Iterable[DailyMetrics]:
        if not 1 <= (end - start).days <= 31:
            raise ValueError("Invalid metrics period")
        refs = [
            self._document(subject, start + timedelta(days=i)) for i in range((end - start).days)
        ]
        for snapshot in self._client.get_all(refs, retry=None, timeout=self._timeout):
            if snapshot.exists:
                yield DailyMetrics.model_validate(snapshot.to_dict())

    def _document(self, subject: str, day: date) -> DocumentReference:
        if not valid_subject(subject):
            raise ValueError("Invalid metrics subject")
        return self._daily.document(f"{subject}_{day.isoformat()}")
