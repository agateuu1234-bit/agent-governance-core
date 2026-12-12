"""AGC Core v0.1 — Lightweight Governance Resolution and Validation Layer."""
from __future__ import annotations

from .resolver import (
    ADVISORY_NOTE,
    LOCKFILE_SCHEMA,
    PACKAGE_EXCLUDED_DIRS,
    PACKAGE_EXCLUDED_FILES,
    STATE_SCHEMA,
    WORK_CLASSES,
    AgcBlockedError,
    compute_package_hash,
    compute_payload_digest,
    discover_skills,
    load_catalog,
    load_lockfile,
    load_state,
    parse_source_roots,
    resolve_task,
)
from .skills_manager import (
    adopt_skill,
    inspect_skill,
    install_skill,
    list_skills,
    rollback_skill,
    search_skills,
    uninstall_skill,
    update_skill,
    verify_skills,
)

from .version import __version__

__all__ = [
    "ADVISORY_NOTE",
    "LOCKFILE_SCHEMA",
    "STATE_SCHEMA",
    "WORK_CLASSES",
    "AgcBlockedError",
    "__version__",
    "adopt_skill",
    "compute_package_hash",
    "compute_payload_digest",
    "discover_skills",
    "inspect_skill",
    "install_skill",
    "list_skills",
    "load_catalog",
    "load_lockfile",
    "load_state",
    "parse_source_roots",
    "resolve_task",
    "rollback_skill",
    "search_skills",
    "uninstall_skill",
    "update_skill",
    "verify_skills",
]
