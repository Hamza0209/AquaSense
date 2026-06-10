import requests
import json

TB_URL       = "http://localhost:8080"
TENANT_EMAIL = "tenant@thingsboard.org"
TENANT_PASS  = "tenant"

# Login
r = requests.post(f"{TB_URL}/api/auth/login",
                  json={"username": TENANT_EMAIL, "password": TENANT_PASS})
token = r.json()["token"]
headers = {"X-Authorization": f"Bearer {token}"}

# Load devices
with open("../iot/device_tokens.json") as f:
    devices = json.load(f)

# Check first device
dev = devices[0]
print(f"Device: {dev['name']}")
print(f"ID:     {dev['device_id']}")

# Check telemetry
r = requests.get(
    f"{TB_URL}/api/plugins/telemetry/DEVICE/{dev['device_id']}"
    "/values/timeseries?keys=temperature,salinity,dissolved_oxygen,ph,current_speed",
    headers=headers)
print(f"\nTelemetry ({r.status_code}):")
print(json.dumps(r.json(), indent=2))

# Check server attributes
r2 = requests.get(
    f"{TB_URL}/api/plugins/telemetry/DEVICE/{dev['device_id']}"
    "/values/attributes/SERVER_SCOPE?keys=score_cobia,score_striped_catfish,score_prawns,best_species,best_score",
    headers=headers)
print(f"\nServer Attributes ({r2.status_code}):")
print(json.dumps(r2.json(), indent=2))