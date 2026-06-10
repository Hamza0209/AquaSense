#!/usr/bin/env python3
"""
scoring_engine.py
=================
Continuously polls ThingsBoard REST API for latest telemetry,
runs pretrained ANFIS models on each sensor node, and writes
suitability scores back to ThingsBoard as computed attributes.

Run (after pretrain_anfis.py and sensor_simulator.py are running):
    python platform/scoring_engine.py

Requirements: pip install requests pandas numpy
"""

import requests
import json
import time
import os
import sys
import pickle
import logging
import numpy as np
import pandas as pd
from datetime import datetime

# Required so pickle can deserialise ANFISGaussianModel from the .pkl files
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../anfis'))
from pretrain_anfis import ANFISGaussianModel  # noqa: F401

# ─────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────
TB_URL        = "http://localhost:8080"
TENANT_EMAIL  = "tenant@thingsboard.org"
TENANT_PASS   = "tenant"
TOKENS_FILE   = "../iot/device_tokens.json"     # relative to platform/
MODEL_DIR     = "../anfis/models"
POLL_INTERVAL = 10         # seconds between scoring cycles
LOG_FILE      = "scoring_engine.log"
SCORE_KEYS    = ["score_cobia", "score_striped_catfish", "score_prawns",
                 "best_species", "best_score", "suitability_grade"]

# ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler(sys.stdout),
    ]
)
log = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────
# THINGSBOARD CLIENT
# ─────────────────────────────────────────────────────────────
class TBClient:
    def __init__(self, url: str, email: str, password: str):
        self.url     = url.rstrip("/")
        self.email   = email
        self.password = password
        self._token  = None
        self._token_expiry = 0

    def _ensure_token(self):
        if time.time() < self._token_expiry - 60:
            return
        r = requests.post(
            f"{self.url}/api/auth/login",
            json={"username": self.email, "password": self.password},
            timeout=10
        )
        r.raise_for_status()
        self._token        = r.json()["token"]
        self._token_expiry = time.time() + 7200   # JWT lasts ~2h
        log.info("ThingsBoard JWT refreshed.")

    def _headers(self) -> dict:
        self._ensure_token()
        return {"X-Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json"}

    def get_latest_telemetry(self, device_id: str, keys: list) -> dict:
        keys_str = ",".join(keys)
        r = requests.get(
            f"{self.url}/api/plugins/telemetry/DEVICE/{device_id}"
            f"/values/timeseries?keys={keys_str}",
            headers=self._headers(), timeout=10
        )
        if r.status_code == 200:
            raw = r.json()
            # Each key → [{"ts": ..., "value": "..."}]
            return {k: float(v[0]["value"]) for k, v in raw.items() if v}
        return {}

    def push_attributes(self, device_id: str, attrs: dict):
        """Push computed suitability scores as server-side attributes."""
        r = requests.post(
            f"{self.url}/api/plugins/telemetry/DEVICE/{device_id}"
            f"/attributes/SERVER_SCOPE",
            json=attrs,
            headers=self._headers(), timeout=10
        )
        return r.status_code == 200

    def push_telemetry(self, token: str, payload: dict):
        """Push a computed telemetry entry via device token (no JWT needed)."""
        r = requests.post(
            f"{self.url}/api/v1/{token}/telemetry",
            json=payload, timeout=10
        )
        return r.status_code == 200


# ─────────────────────────────────────────────────────────────
# MODEL LOADER
# ─────────────────────────────────────────────────────────────
def load_models(model_dir: str) -> dict:
    models = {}
    for species in ["Cobia", "Striped_Catfish", "Prawns"]:
        path = os.path.join(model_dir, f"anfis_{species}.pkl")
        if not os.path.exists(path):
            log.warning(f"Model not found: {path}")
            continue
        with open(path, "rb") as f:
            models[species] = pickle.load(f)
        log.info(f"Loaded model: {species}  ({path})")
    return models


# ─────────────────────────────────────────────────────────────
# FEATURE ENGINEERING (mirrors sensor_simulator output)
# ─────────────────────────────────────────────────────────────
TELEMETRY_KEYS = [
    "temperature", "salinity", "dissolved_oxygen",
    "ph", "current_speed", "data_quality"
]

def suitability_grade(score: float) -> str:
    if score >= 0.75: return "Excellent"
    if score >= 0.55: return "Good"
    if score >= 0.35: return "Marginal"
    return "Unsuitable"


def score_telemetry(telemetry: dict, models: dict) -> dict:
    """Run all ANFIS models on a telemetry dict, return enriched results."""
    scores = {}
    for species, model in models.items():
        try:
            s = model.predict_single(telemetry)
        except Exception:
            s = 0.0
        scores[f"score_{species.lower()}"] = round(s, 4)

    if scores:
        best_species = max(scores, key=scores.get)
        best_score   = scores[best_species]
    else:
        best_species, best_score = "unknown", 0.0

    scores["best_species"]     = best_species.replace("score_", "").replace("_", " ").title()
    scores["best_score"]       = round(best_score, 4)
    scores["suitability_grade"] = suitability_grade(best_score)
    scores["scored_at"]        = datetime.utcnow().isoformat()
    scores["data_quality"]     = telemetry.get("data_quality", 1.0)
    return scores


# ─────────────────────────────────────────────────────────────
# SCORING CYCLE
# ─────────────────────────────────────────────────────────────
def run_scoring_cycle(devices: list, models: dict, tb: TBClient):
    cycle_start = time.time()
    scored = 0
    skipped = 0

    for dev in devices:
        device_id = dev["device_id"]
        token     = dev["token"]

        telemetry = tb.get_latest_telemetry(device_id, TELEMETRY_KEYS)
        if len(telemetry) < 3:
            skipped += 1
            continue

        result = score_telemetry(telemetry, models)

        # Push scores as both attributes (queryable) and telemetry (time-series chart)
        tb.push_attributes(device_id, result)
        tb.push_telemetry(token, {k: v for k, v in result.items()
                                  if isinstance(v, (int, float))})
        scored += 1

    elapsed = time.time() - cycle_start
    log.info(f"Scoring cycle done: {scored} scored, {skipped} skipped, "
             f"{elapsed:.2f}s elapsed.")
    return scored, skipped


# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────
def main():
    log.info("═" * 60)
    log.info("  Aquaculture ANFIS Scoring Engine  starting")
    log.info("═" * 60)

    # Load device registry
    tokens_path = os.path.join(os.path.dirname(__file__), TOKENS_FILE)
    if not os.path.exists(tokens_path):
        log.error(f"Token file not found: {tokens_path}")
        sys.exit(1)
    with open(tokens_path) as f:
        devices = json.load(f)
    log.info(f"Loaded {len(devices)} device registrations.")

    # Load pretrained models
    model_path = os.path.join(os.path.dirname(__file__), MODEL_DIR)
    models = load_models(model_path)
    if not models:
        log.error("No ANFIS models found. Run: python anfis/pretrain_anfis.py")
        sys.exit(1)

    # ThingsBoard client
    tb = TBClient(TB_URL, TENANT_EMAIL, TENANT_PASS)

    log.info(f"Polling interval: {POLL_INTERVAL}s  |  Models: {list(models.keys())}")
    log.info("Starting scoring loop... (Ctrl+C to stop)")

    cycle = 0
    try:
        while True:
            cycle += 1
            log.info(f"── Cycle {cycle} ──")
            run_scoring_cycle(devices, models, tb)
            time.sleep(POLL_INTERVAL)
    except KeyboardInterrupt:
        log.info("Scoring engine stopped.")

if __name__ == "__main__":
    main()