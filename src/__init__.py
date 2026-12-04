"""Zomato AI Data Engineering source package."""

from __future__ import annotations

import os

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
# Preload chromadb before pandas/pyarrow/matplotlib to avoid Windows C++ DLL collisions in hnswlib
try:
    import chromadb  # noqa: F401
except Exception:
    pass
