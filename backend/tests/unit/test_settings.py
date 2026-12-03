from __future__ import annotations

import json

from app.settings import Settings


def test_comma_separated_paths_and_origins(monkeypatch, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    monkeypatch.setenv("ALLOWED_ROOTS", f"{first},{second}")
    monkeypatch.setenv("WATCH_ROOTS", str(first))
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")

    settings = Settings(_env_file=None)

    assert settings.allowed_roots == [first.resolve(), second.resolve()]
    assert settings.watch_roots == [first.resolve()]
    assert settings.cors_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_json_array_paths(monkeypatch, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    monkeypatch.setenv("ALLOWED_ROOTS", json.dumps([str(first), str(second)]))

    settings = Settings(_env_file=None)

    assert settings.allowed_roots == [first.resolve(), second.resolve()]
