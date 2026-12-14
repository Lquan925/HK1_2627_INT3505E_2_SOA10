"""Điểm vào cấp repo gốc cho kịch bản Demo Bảo mật (chuyển tiếp sang backend/scripts/demo_security.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

TARGET = Path(__file__).resolve().parents[1] / "backend" / "scripts" / "demo_security.py"
spec = importlib.util.spec_from_file_location("backend_demo_security", TARGET)
if spec is None or spec.loader is None:
    raise RuntimeError(f"Không nạp được kịch bản tại {TARGET}")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

if __name__ == "__main__":
    raise SystemExit(module.main())
