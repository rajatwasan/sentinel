"""Paths and settings. Everything is local; nothing here reaches the network."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = Path(os.environ.get("SENTINEL_DATA_DIR", BASE_DIR / "data"))
EVIDENCE_DIR = DATA_DIR / "evidence"
DB_PATH = DATA_DIR / "sentinel.db"
PRIVATE_KEY_PATH = DATA_DIR / "signing_key.pem"
PUBLIC_KEY_PATH = DATA_DIR / "public_key.txt"
SCENARIO_PATH = DATA_DIR / "scenarios.json"

POLICY_PATH = Path(os.environ.get("SENTINEL_POLICY_FILE", BASE_DIR / "policies.yaml"))
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"

# Demo auth: one static key. Not a secret, not a security boundary.
API_KEY = os.environ.get("SENTINEL_API_KEY", "demo")

KEY_ID = "sentinel-demo-key-1"
API_BASE = os.environ.get("SENTINEL_API_BASE", "http://localhost:8080/v1")
