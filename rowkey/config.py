"""Settings every lab reads from the environment (scripts/lib.sh loads them from .env)."""
import os

PROJECT = os.environ["BT_PROJECT"]
INSTANCE = os.environ["BT_INSTANCE"]
