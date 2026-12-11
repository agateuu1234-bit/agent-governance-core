"""AGC Studio — Optional local desktop governance management UI for AGC Core."""
from __future__ import annotations

from .server import StudioConfig, create_studio_server, run_studio

__all__ = ["StudioConfig", "create_studio_server", "run_studio"]
__version__ = "0.1.0"
