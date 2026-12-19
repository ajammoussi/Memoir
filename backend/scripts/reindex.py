"""Queue a reindex for all documents (or a subset).

    python scripts/reindex.py [--doc-id UUID ...] [--base-url http://localhost:8000]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--doc-id", action="append", default=[])
    parser.add_argument("--base-url", default="http://localhost:8000")
    args = parser.parse_args()
    response = httpx.post(
        f"{args.base_url}/api/admin/reindex",
        json={"doc_ids": args.doc_id},
        timeout=60.0,
    )
    response.raise_for_status()
    print("queued", len(response.json()["job_ids"]), "jobs")


if __name__ == "__main__":
    main()
