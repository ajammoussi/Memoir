"""Seed the workspace with a folder and wait until it is indexed.

    python scripts/seed_demo.py tests/eval/corpus [--base-url http://localhost:8000]
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"


async def seed(folder: Path, base_url: str, timeout: float) -> None:
    staged = DATA_DIR / "seed-demo"
    staged.mkdir(parents=True, exist_ok=True)
    for path in folder.iterdir():
        if path.is_file():
            shutil.copy2(path, staged / path.name)
    async with httpx.AsyncClient(base_url=base_url, timeout=60.0) as client:
        response = await client.post(
            "/api/sources",
            json={
                "kind": "local",
                "uri": str(staged),
                "display_name": "demo corpus",
                "recursive": False,
            },
        )
        response.raise_for_status()
        created = response.json()
        print("source", created["source"]["id"], "job", created.get("job_id"))
        deadline = time.time() + timeout
        while time.time() < deadline:
            status = (await client.get("/api/workspace/status")).json()
            if status["jobs"]["queued"] == 0 and status["jobs"]["running"] == 0:
                break
            await asyncio.sleep(3)
        documents = (await client.get("/api/documents?limit=1000")).json()
        print("documents", documents["total"], "status", status["jobs"])
        for item in documents["items"][:20]:
            print(f"  {item['status']:<8} {item['num_chunks']:>2} chunks  {item['file_name']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--timeout", type=float, default=900.0)
    args = parser.parse_args()
    if not args.folder.is_dir():
        raise SystemExit(f"not a directory: {args.folder}")
    asyncio.run(seed(args.folder, args.base_url, args.timeout))


if __name__ == "__main__":
    main()
