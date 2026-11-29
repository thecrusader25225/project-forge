from pathlib import Path
import yaml
from forge.config import get_settings


def load_sources() -> dict:
    path = get_settings().sources_file
    if not path.exists():
        raise FileNotFoundError(f"Source configuration not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}
