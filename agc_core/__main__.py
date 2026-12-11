"""Module entrypoint for `python3 -m agc_core`."""
from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
