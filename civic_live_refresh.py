#!/usr/bin/env python3
"""Refresh bounded public feeds without embeddings, model requests or web writes."""

import argparse
import json
import os
from pathlib import Path
import sqlite3

from dotenv import dotenv_values

from app import (
    civic_conversation,
    civic_landing_webcast,
    civic_legistar_status,
    civic_live,
    civic_store,
)
from app.private_files import private_file

ROOT = Path(__file__).resolve().parent
SOURCE_IDS = ("treasury", "world_debt", "census", "weather", "council")


def _census_key(database):
    key = os.environ.get("CENSUS_API_KEY", "").strip()
    path = Path(database).parent / "census.env"
    if not key and path.exists():
        private_file(path, reject_insecure=True)
        key = str(dotenv_values(path).get("CENSUS_API_KEY") or "").strip()
    return key or None


def main(argv=None):
    """Only fixed providers can be selected, and the key stays out of output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database",
        type=Path,
        default=Path(os.getenv("CIVIC_DATABASE", str(ROOT / "runtime/civic.sqlite3"))),
    )
    parser.add_argument(
        "--force", action="store_true", help="ignore provider cache age"
    )
    parser.add_argument("--source", action="append", choices=SOURCE_IDS)
    args = parser.parse_args(argv)
    try:
        civic_store.initialize(args.database)
        report = civic_live.refresh(
            args.database,
            force=args.force,
            source_ids=args.source,
            census_key=_census_key(args.database),
        )
        if not args.source:
            civic_legistar_status.refresh(args.database)
            civic_landing_webcast.refresh(args.database)
            civic_conversation.prune(args.database)
        public = civic_live.snapshot(args.database)
        result = {
            "status": report["status"],
            "updated_ids": report.get("updated_ids", []),
            "skipped_ids": report.get("skipped_ids", []),
            "legistar_status": public["legistar_status"],
            "sources": {
                name: {
                    key: value.get(key)
                    for key in ("status", "as_of", "fetched_at", "message")
                }
                for name, value in public["sources"].items()
            },
            "model_requests": 0,
            "embedding_requests": 0,
        }
        print(json.dumps(result, indent=2))
        return 0 if report["status"] in {"ok", "busy"} else 1
    except (ValueError, OSError, sqlite3.Error):
        print(
            json.dumps(
                {
                    "status": "error",
                    "message": (
                        "The public-data refresh did not complete. "
                        "Check the saved source status."
                    ),
                }
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
