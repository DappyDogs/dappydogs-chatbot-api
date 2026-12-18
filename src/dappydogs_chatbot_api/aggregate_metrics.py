"""Rebuild one UTC day of chatbot metrics from retained events."""

import argparse
import os
from datetime import date
from typing import Protocol, cast

from google.cloud.firestore import Client

from dappydogs_chatbot_api.adapters.metrics import FirestoreMetricsStore
from dappydogs_chatbot_api.application.metrics import rebuild_metrics_day


class _Closable(Protocol):
    def close(self) -> None: ...


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--database", default="(default)")
    parser.add_argument("--day", required=True, type=date.fromisoformat)
    parser.add_argument("--allow-cloud-metrics-write", action="store_true")
    args = parser.parse_args()
    emulator = os.getenv("FIRESTORE_EMULATOR_HOST")
    if emulator:
        if emulator != "127.0.0.1:8180" or not args.project.startswith("demo-"):
            parser.error("Use a demo project and the local Firestore emulator")
    elif not args.allow_cloud_metrics_write:
        parser.error("Cloud writes require --allow-cloud-metrics-write")

    client = Client(project=args.project, database=args.database)
    try:
        count = rebuild_metrics_day(FirestoreMetricsStore(client), args.day)
        print(f"Rebuilt {count} account summaries for {args.day.isoformat()}")
    finally:
        cast(_Closable, client).close()


if __name__ == "__main__":
    main()
