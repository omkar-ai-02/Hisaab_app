"""Hisaab Agent package — ensures repo root is on sys.path for packages.shared in local dev."""

from __future__ import annotations

import sys
from pathlib import Path

_THIS = Path(__file__).resolve()
if len(_THIS.parents) > 3:
    _REPO_ROOT = _THIS.parents[3]
    if (_REPO_ROOT / "packages").is_dir() and str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))
