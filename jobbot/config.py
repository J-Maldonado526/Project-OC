from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(os.environ.get("JOBBOT_HOME", Path(__file__).resolve().parent.parent))
CONFIG_DIR = ROOT / "config"
PROFILE_DIR = ROOT / "profile"
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
INBOX_FILE = ROOT / "inbox.txt"


def _load_env_file() -> None:
    """Minimal .env loader so keys can live in a gitignored file."""
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env_file()


def load_yaml(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return default if data is None else data


def search_config() -> dict:
    return load_yaml(CONFIG_DIR / "search.yaml", {})


def companies_config() -> dict:
    cfg = load_yaml(CONFIG_DIR / "companies.yaml", {}) or {}
    discovered = load_yaml(DATA_DIR / "discovered_companies.yaml", {}) or {}
    merged: dict[str, list[str]] = {}
    for src in (cfg, discovered):
        for ats, slugs in src.items():
            merged.setdefault(ats, [])
            for s in slugs or []:
                if s not in merged[ats]:
                    merged[ats].append(s)
    return merged


def master_resume() -> dict:
    path = PROFILE_DIR / "master_resume.yaml"
    data = load_yaml(path)
    if not data:
        raise SystemExit(
            f"No master resume at {path}.\n"
            "Run `jobbot import-resume <your_resume.docx>` or copy profile.example/ to profile/."
        )
    return data


def answers() -> dict:
    return load_yaml(PROFILE_DIR / "answers.yaml", {}) or {}


def settings() -> dict:
    """Model and behavior settings, overridable by env vars."""
    cfg = load_yaml(CONFIG_DIR / "settings.yaml", {}) or {}
    return {
        "model": os.environ.get("JOBBOT_MODEL", cfg.get("model", "claude-opus-5-5")),
        "effort_tailor": cfg.get("effort_tailor", "high"),
        "effort_score": cfg.get("effort_score", "low"),
        "pdf": cfg.get("pdf", True),
        "cover_letter": cfg.get("cover_letter", "auto"),
        "skills_priority": cfg.get("skills_priority", []),
        "headline_title": cfg.get("headline_title", ""),
        "headline_mode": cfg.get("headline_mode", "target"),
        "headline_allowed_titles": cfg.get("headline_allowed_titles") or [],
        "skills_exclude_certifications": cfg.get("skills_exclude_certifications", True),
        "browser_path": os.environ.get("JOBBOT_CHROMIUM_PATH", cfg.get("browser_path") or ""),
    }


def ensure_dirs() -> None:
    for d in (DATA_DIR, OUTPUT_DIR):
        d.mkdir(parents=True, exist_ok=True)
