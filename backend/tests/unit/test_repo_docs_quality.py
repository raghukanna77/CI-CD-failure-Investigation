"""Documentation quality checks for repository Markdown files (Phase 20).

These checks run without network access and keep project documentation honest:
relative links resolve, fenced code blocks are balanced, and required
contributor/security/operational files stay present.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
MARKDOWN_FILES = sorted(
    p
    for p in [REPO_ROOT / "README.md", REPO_ROOT / "CONTRIBUTING.md", REPO_ROOT / "SECURITY.md"]
    + list((REPO_ROOT / "docs").rglob("*.md"))
    + [REPO_ROOT / "frontend" / "README.md"]
    if p.is_file()
)
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
EXTERNAL_PREFIXES = ("http://", "https://", "mailto:", "#")
REQUIRED_FILES = (
    "README.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CHANGELOG.md",
    "DEVELOPMENT_PROGRESS.md",
    "docs/api/README.md",
    "docs/api/openapi.json",
    "docs/architecture/overview.md",
    "docs/ci-cd/README.md",
    "docs/deployment/README.md",
    "docs/deployment/RUNBOOK.md",
    "docs/security/THREAT_MODEL.md",
    "docs/security/SECURITY_ARCHITECTURE.md",
    "docs/security/SKILLS.md",
    ".env.example",
    ".gitleaks.toml",
    ".github/workflows/ci.yml",
    "docker-compose.yml",
    "docker-compose.prod.yml",
)


def test_required_repository_documents_exist() -> None:
    missing = [rel for rel in REQUIRED_FILES if not (REPO_ROOT / rel).is_file()]
    assert missing == [], f"missing required repository files: {missing}"


def test_markdown_relative_links_resolve() -> None:
    assert MARKDOWN_FILES, "no Markdown files discovered"
    missing: list[str] = []
    for path in MARKDOWN_FILES:
        text = path.read_text(encoding="utf-8")
        for match in LINK_RE.finditer(text):
            raw = match.group(1).strip("<>")
            if raw.startswith(EXTERNAL_PREFIXES):
                continue
            target = raw.split("#", 1)[0]
            if not target:
                continue
            if not (path.parent / target).resolve().exists():
                missing.append(f"{path.relative_to(REPO_ROOT)}: {raw}")
    assert missing == [], "broken relative Markdown links:\n" + "\n".join(missing)


def test_markdown_code_fences_are_balanced() -> None:
    unbalanced: list[str] = []
    for path in MARKDOWN_FILES:
        fences = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.lstrip()
            if stripped.startswith("```") or stripped.startswith("~~~"):
                fences += 1
        if fences % 2:
            unbalanced.append(f"{path.relative_to(REPO_ROOT)} ({fences} fences)")
    assert unbalanced == [], "unbalanced Markdown code fences: " + ", ".join(unbalanced)
