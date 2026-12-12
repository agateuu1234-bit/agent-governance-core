"""AGC Studio — Optional local desktop governance management UI for AGC Core."""
from __future__ import annotations

from .server import StudioConfig, create_studio_server, run_studio

from agc_core.version import __version__

__all__ = ["StudioConfig", "__version__", "create_studio_server", "run_studio"]
