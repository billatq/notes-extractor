"""Configuration settings for the note capturer script."""

import os
from pathlib import Path

# LM Studio API endpoint
LM_STUDIO_URL = "http://localhost:1234/v1/chat/completions"

# Image processing settings
IMAGE_DPI = 300

# Output directory (relative to script location)
OUTPUT_DIR = "notes"

# Model settings
DEFAULT_MODEL = "qwen/qwen3-vl-8b"

# Date format for filenames
DATE_FORMAT = "%Y-%m-%d"

# Sequence letter pattern
SEQUENCE_PATTERN = r"([A-Z])$"

# Maximum words in description for filename
MAX_DESCRIPTION_WORDS = 5

# Maximum characters in description for filename
MAX_DESCRIPTION_CHARS = 50

# Retry settings for LM Studio
MAX_RETRIES = 3
RETRY_DELAY = 2  # seconds

# Environment variables (loaded from .env file)
def get_env_var(key: str, default: str = None) -> str:
    """Get environment variable with fallback to default."""
    return os.environ.get(key, default)

# Validate configuration
def validate_config():
    """Validate configuration settings."""
    if not LM_STUDIO_URL:
        raise ValueError("LM_STUDIO_URL must be set in config.py or .env file")

    if OUTPUT_DIR:
        output_path = Path(OUTPUT_DIR)
        output_path.mkdir(parents=True, exist_ok=True)