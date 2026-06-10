#!/usr/bin/env python3
"""
provision_devices.py
====================
Automatically creates 50 virtual sensor devices in ThingsBoard 3.x,
assigns them to the Tenant, and saves all access tokens to
`device_tokens.json` for use by the simulator.

Run ONCE after `docker compose up -d` and ThingsBoard is healthy:
    python provision_devices.py

Requirements:  pip install requests
"""

import requests
import json
import time
import sys
import os
import random

# ─────────────────────────────────────────────
TB_URL      = "http://localhost:8080"
ADMIN_EMAIL = "tenant@thingsboard.org"
ADMIN_PASS  = "tenant"
NUM_DEVICES = 50
OUT_FILE    = "device_tokens.json"
# ─────────────────────────────────────────────

REGION_GRID = {
    "Andaman_Sea_North":   {"lat_range": (13.0, 15.0), "lon_range": (97.0, 99.0),  "count": 10},
    "Andaman_Sea_South":   {"lat_range": (10.0, 12.0), "lon_range": (97.5, 99.5),  "count": 10},
    "Bay_Central_East":    {"lat_range": (14.0, 17.0), "lon_range": (84.0, 87.0),  "count": 10},
    "Bay_Northern_Coast":  {"lat_range": (18.0, 21.0), "lon_range": (85.0, 89.0),  "count": 10},
    "Bay_Offshore_Deep":   {"lat_range": (11.0, 14.0), "lon_range": (88.0, 92.0),  "count": 10},
}

def wait_for_thingsboard(max_retries=30):
    print("⏳  Waiting for ThingsBoard to be ready...")
    for attempt in range(max_retries):
        try:
            r = requests.get(f"{TB_URL}/api/noauth/activate", timeout=5)
            if r.status_code in (200, 400, 404):
                print("✅  ThingsBoard is ready.")
                return
        except requests.ConnectionError:
            pass
        print(f"    [{attempt+1}/{max_retries}] not ready yet — retrying in 10s...")
        time.sleep(10)
    print("❌  ThingsBoard did not start in time. Check docker compose logs thingsboard")
    sys.exit(1)

def get_token():
    resp = requests.post(
        f"{TB_URL}/api/auth/login",
        json={"username": ADMIN_EMAIL, "password": ADMIN_PASS},
        headers={"Content-Type": "application/json"},
    )
    if resp.status_code != 200:
        print(f"❌  Login failed: {resp.status_code} {resp.text}")
        sys.exit(1)
    token = resp.json()["token"]
    print("🔑  Tenant login successful.")
    return token

def create_device(headers, name, lat, lon):
    payload = {
        "name": name,
        "type": "DEFAULT",
        "additionalInfo": {
            "latitude": lat,
            "longitude": lon,
            "description": "Synthetic oceanographic sensor node"
        }
    }
    r = requests.post(f"{TB_URL}/api/device", json=payload, headers=headers)
    if r.status_code != 200:
        print(f"  ⚠️  Could not create {name}: {r.status_code} {r.text}")
        return None
    return r.json()["id"]["id"]

def get_access_token(headers, device_id):
    r = requests.get(f"{TB_URL}/api/device/{device_id}/credentials", headers=headers)
    if r.status_code != 200:
        return None
    return r.json().get("credentialsId")

def main():
    wait_for_thingsboard()
    jwt = get_token()
    headers = {"Content-Type": "application/json", "X-Authorization": f"Bearer {jwt}"}

    devices = []
    device_index = 1

    print(f"\n📡  Provisioning {NUM_DEVICES} sensor nodes across 5 regions...\n")

    for region_name, cfg in REGION_GRID.items():
        lat_min, lat_max = cfg["lat_range"]
        lon_min, lon_max = cfg["lon_range"]

        for _ in range(cfg["count"]):
            lat = round(random.uniform(lat_min, lat_max), 4)
            lon = round(random.uniform(lon_min, lon_max), 4)
            name = f"AquaSensor_{device_index:03d}_{region_name}"

            dev_id = create_device(headers, name, lat, lon)
            if dev_id is None:
                device_index += 1
                continue

            token = get_access_token(headers, dev_id)
            if token is None:
                print(f"  ⚠️  No token for {name}")
                device_index += 1
                continue

            devices.append({
                "index": device_index,
                "name": name,
                "region": region_name,
                "lat": lat,
                "lon": lon,
                "device_id": dev_id,
                "token": token,
            })
            print(f"  [{device_index:02d}/50] {name}  →  token: {token[:12]}...")
            device_index += 1
            time.sleep(0.1)

    with open(OUT_FILE, "w") as f:
        json.dump(devices, f, indent=2)

    print(f"\n✅  {len(devices)} devices provisioned.")
    print(f"📁  Tokens saved → {OUT_FILE}")
    print(f"\n🚀  Next step:  python sensor_simulator.py\n")

if __name__ == "__main__":
    main()