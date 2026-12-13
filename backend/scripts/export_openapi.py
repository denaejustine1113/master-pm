"""Write docs/design/openapi.json (the contract the UI is designed and built against)."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402

out = Path(__file__).resolve().parents[2] / "docs" / "design" / "openapi.json"
out.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as d:
    out.write_text(json.dumps(create_app(load_settings(d)).openapi(), indent=2))
print(out)
