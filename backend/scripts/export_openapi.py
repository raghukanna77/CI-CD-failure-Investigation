"""Export the deterministic OpenAPI schema to a JSON file.

Usage (from ``backend/``)::

    uv run python scripts/export_openapi.py ../docs/api/openapi.json

The script supplies placeholder environment values so it never needs a running
database or real credentials, and uses explicit test settings to keep output
deterministic across environments.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://docs:docs@localhost:5432/docs")

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"


def build_schema() -> dict:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="postgresql+psycopg://docs:docs@localhost:5432/docs",
    )
    return create_app(settings).openapi()


def main() -> None:
    output = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    schema = build_schema()
    output.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {output} ({len(schema.get('paths', {}))} paths)")


if __name__ == "__main__":
    main()
