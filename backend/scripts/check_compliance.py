"""Hackathon compliance checks: local <4B models, no proprietary LLM APIs.

    python scripts/check_compliance.py [--out COMPLIANCE.md]
"""

from __future__ import annotations

import argparse
import ipaddress
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
APP = ROOT / "app"
FORBIDDEN_IMPORTS = (
    "openai",
    "anthropic",
    "google.generativeai",
    "cohere",
    "mistralai",
    "replicate",
    "groq",
    "together",
)
FORBIDDEN_KEYS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "COHERE_API_KEY", "MISTRAL_API_KEY")
PARAM_SIZE_RE = re.compile(r"([\d.]+)\s*([BM])", re.IGNORECASE)


def scan_imports() -> list[str]:
    problems: list[str] = []
    for path in APP.rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for module in FORBIDDEN_IMPORTS:
            if re.search(rf"^\s*(?:from|import)\s+{re.escape(module)}\b", text, re.MULTILINE):
                problems.append(f"{path.relative_to(ROOT)} imports {module}")
        for key in FORBIDDEN_KEYS:
            if key in text:
                problems.append(f"{path.relative_to(ROOT)} references {key}")
    return problems


def is_local_host(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host.endswith(".local") or host.endswith(".internal")
    return address.is_private or address.is_loopback


def parse_params(size: str) -> float | None:
    if not size:
        return None
    match = PARAM_SIZE_RE.search(size)
    if not match:
        digits = re.search(r"[\d.]+", size)
        return float(digits.group(0)) if digits else None
    value = float(match.group(1))
    return value * 1_000 if match.group(2).upper() == "B" else value / 1000


def check_models(base_url: str) -> tuple[list[str], list[dict]]:
    problems: list[str] = []
    entries: list[dict] = []
    try:
        response = httpx.get(f"{base_url}/api/tags", timeout=5.0)
        response.raise_for_status()
    except Exception as exc:
        return [f"Ollama unreachable at {base_url}: {exc}"], entries
    models = response.json().get("models", [])
    for model in models:
        name = model.get("name") or model.get("model") or ""
        details = model.get("details") or {}
        size_label = details.get("parameter_size") or ""
        parameters = parse_params(size_label)
        entries.append({"name": name, "parameter_size": size_label, "parameters_b": parameters})
    return problems, entries


def evaluate_model(name: str, entries: list[dict]) -> list[str]:
    problems = []
    match = next((entry for entry in entries if entry["name"] == name), None)
    if match is None:
        return [f"model {name!r} is not installed in Ollama"]
    if match["parameters_b"] is None:
        return [f"model {name!r} has an unknown parameter size"]
    if match["parameters_b"] >= 4.0:
        problems.append(f"model {name!r} has {match['parameters_b']}B parameters (limit <4B)")
    return problems


def main() -> None:
    from app.settings import get_settings

    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "COMPLIANCE.md")
    args = parser.parse_args()
    settings = get_settings()
    problems: list[str] = []

    problems.extend(scan_imports())
    if not settings.allow_remote_ollama and not is_local_host(settings.ollama_base_url):
        problems.append(f"Ollama host is not local: {settings.ollama_base_url}")

    model_problems, entries = check_models(settings.ollama_base_url)
    problems.extend(model_problems)
    if entries:
        problems.extend(evaluate_model(settings.ollama_chat_model, entries))
        problems.extend(evaluate_model(settings.ollama_vlm_model, entries))
    else:
        problems.append("no Ollama models could be enumerated")

    commit = ""
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True, cwd=ROOT.parent
        ).strip()
    except Exception:
        commit = "unknown"

    status = "PASS" if not problems else "FAIL"
    lines = [
        "# Model & API Compliance",
        "",
        f"- Status: **{status}**",
        f"- Chat model: {settings.ollama_chat_model} (local, Ollama)",
        f"- VLM model: {settings.ollama_vlm_model} (local, Ollama)",
        "- Embeddings/reranker: BAAI/bge-small-en-v1.5, Qdrant/bm25, "
        "Xenova/ms-marco-MiniLM-L-6-v2 (non-generative, local ONNX)",
        "- External LLM APIs: " + ("none detected" if not scan_imports() else "DETECTED (see failures)"),
        f"- Ollama URL: {settings.ollama_base_url}",
        f"- Commit: {commit}",
        f"- Checked at: {datetime.now(tz=UTC).isoformat()}",
        "",
    ]
    if entries:
        lines.extend(["## Installed models", "", "| model | parameter size |", "| --- | --- |"])
        lines.extend(f"| {entry['name']} | {entry['parameter_size'] or 'unknown'} |" for entry in entries)
        lines.append("")
    if problems:
        lines.extend(["## Failures", ""])
        lines.extend(f"- {problem}" for problem in problems)
        lines.append("")
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"compliance: {status} ({len(problems)} problems) -> {args.out}")
    for problem in problems:
        print(" -", problem)
    if problems:
        raise SystemExit(1)


if __name__ == "__main__":
    sys.exit(main())
