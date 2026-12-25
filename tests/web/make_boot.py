"""Writes the bootstrap JSON that tests/web/ui_smoke.js loads (run from repo root)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import web_app
out = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/jsdomtest/boot.json")
out.write_text(json.dumps(web_app.Api().bootstrap()), encoding="utf-8")
print("wrote", out)
