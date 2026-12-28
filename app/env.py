"""Umgebungsvariablen (Geheimnisse gehören hierher, nie in die Datenbank)."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def get(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


DATA_DIR = Path(get("DATA_DIR") or "data")
