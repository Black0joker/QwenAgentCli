"""Filesystem base paths (source checkout vs frozen executable)."""
from __future__ import annotations

import sys
from pathlib import Path

if getattr(sys, 'frozen', False):
    _BASE = Path(sys.executable).parent
else:
    _BASE = Path(__file__).parent.parent.parent

# Path to the CA certificate used for request interception
# _CERT_PATH = str(_BASE / "cert.pem")
_CERT_PATH = None
