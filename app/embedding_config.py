"""Shared embedding identity for API calls, local indexes and PostgreSQL validation."""
import os
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_MODEL = "nvidia/nemotron-3.5-embed-8b:free"
DEFAULT_DIMENSIONS = 4096


def load_config(file):
    config = dotenv_values(file)
    model = (config.get("EMBEDDING_MODEL") or os.environ.get("EMBEDDING_MODEL") or DEFAULT_MODEL).strip()
    value = config.get("EMBEDDING_DIMENSIONS") or os.environ.get("EMBEDDING_DIMENSIONS") or str(DEFAULT_DIMENSIONS)
    try:
        dimensions = int(value)
        if not 1 <= dimensions <= 16000:
            raise ValueError
    except ValueError:
        raise ValueError("EMBEDDING_DIMENSIONS debe ser un entero entre 1 y 16000.") from None
    if not model or "/" not in model:
        raise ValueError("EMBEDDING_MODEL debe ser un identificador de OpenRouter (proveedor/modelo).")
    return model, dimensions


MODEL_ID, DIMENSIONS = load_config(Path(__file__).parent / ".env")
