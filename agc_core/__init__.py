"""AGC Core v0.1 — Lightweight Governance Resolution and Validation Layer."""
from __future__ import annotations

from .resolver import (
    ADVISORY_NOTE,
    STATE_SCHEMA,
    WORK_CLASSES,
    AgcBlockedError,
    discover_skills,
    load_catalog,
    load_state,
    parse_source_roots,
    resolve_task,
)

__version__ = "0.1.0"

__all__ = [
    "ADVISORY_NOTE",
    "STATE_SCHEMA",
    "WORK_CLASSES",
    "AgcBlockedError",
    "__version__",
    "discover_skills",
    "load_catalog",
    "load_state",
    "parse_source_roots",
    "resolve_task",
]
