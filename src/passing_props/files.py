"""Paths, JSON IO, and hashing. No network and no model calls."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from passing_props.errors import FailClosedError


def repo_root() -> Path:
    start = Path(__file__).resolve()
    for candidate in [start.parent, *start.parents]:
        schema = candidate / "schemas" / "v1" / "research.schema.json"
        if schema.is_file():
            return candidate
    raise FailClosedError(
        "Cannot find schemas/v1/research.schema.json above the package.",
        stage="validate",
    )


def read_json(path: Path, *, stage: str) -> dict[str, Any]:
    if not path.exists():
        raise FailClosedError(f"Missing artifact: {path}", stage=stage)
    if not path.is_file():
        raise FailClosedError(f"Artifact path is not a file: {path}", stage=stage)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FailClosedError(f"Cannot read {path}: {exc}", stage=stage) from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FailClosedError(f"Invalid JSON in {path}: {exc}", stage=stage) from None
    if not isinstance(data, dict):
        raise FailClosedError(f"{path} must be a JSON object", stage=stage)
    return data


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(path)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not text.endswith("\n"):
        text += "\n"
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def clear_file(path: Path) -> None:
    if path.is_file():
        path.unlink()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def isoformat_z(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise FailClosedError("timestamps must be timezone-aware", stage="validate")
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def redact(text: str, secret: str | None = None) -> str:
    cleaned = re.sub(r"apiKey=[^&\s]+", "apiKey=REDACTED", text)
    cleaned = re.sub(r"Bearer\s+\S+", "Bearer REDACTED", cleaned)
    if secret:
        cleaned = cleaned.replace(secret, "REDACTED")
    return cleaned


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
