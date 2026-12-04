"""Zomato AI Data Engineering source package."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
# Preload chromadb on Windows before pandas/pyarrow/matplotlib to avoid C++ DLL collisions in hnswlib
if sys.platform == "win32":
    try:
        import chromadb  # noqa: F401
    except Exception:
        pass
