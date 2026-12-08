"""Shared configuration: loads the project's .env and resolves the database path.

Real environment variables always win over .env, so container deployments are
unaffected. Relative VITALX_DB_PATH values are resolved from the project root,
so every script uses the same database whichever folder it is started from.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")

DB_PATH = str(PROJECT_ROOT / (os.getenv("VITALX_DB_PATH") or "server/ward_monitor.db"))
