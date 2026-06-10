    #!/usr/bin/env python3
"""
sensor_simulator.py
===================
Industrial-grade virtual IoT sensor simulator for 50 nodes
across 5 Bay of Bengal regions. Publishes MQTT telemetry
to ThingsBoard every N seconds.

Features
--------
  - Gaussian noise around region-realistic baselines
  - Realistic missing-value injection (sensor dropout, network gaps)
  - Forward-fill + median imputation before publishing
  - Exponential drift to simulate seasonal / tidal changes
  - Per-sensor fault states (stuck reading, spike, dropout)
  - Rich console dashboard (color-coded by suitability)
  - Persists a rolling 10-reading buffer per sensor for imputation

Run:
    pip install paho-mqtt colorama
    python sensor_simulator.py

Reads device_tokens.json produced by provision_devices.py.
"""

import paho.mqtt.client as mqtt
import json, time, random, math, sys, os, threading
from collections import deque
from datetime import datetime
from colorama import init as colorama_init, Fore, Style

colorama_init(autoreset=True)

# ─────────────────────────────────────────────────────────────
# CONFIGURATION
# ─────────────────────────────────────────────────────────────
THINGSBOARD_HOST  = "localhost"
MQTT_PORT         = 1883
PUBLISH_INTERVAL  = 5          # seconds between batches
TOKENS_FILE       = "device_tokens.json"

# Missing-value simulation probabilities
DROPOUT_PROB      = 0.04       # 4%  chance a sensor reading goes None this tick
SENSOR_FAULT_PROB = 0.01       # 1%  chance a sensor enters a fault state
FAULT_DURATION    = (3, 10)    # fault lasts 3–10 ticks

# Rolling buffer length for imputation
BUFFER_LEN        = 10

# ─────────────────────────────────────────────────────────────
# REGION OCEANOGRAPHIC PROFILES
# Five distinct Bay of Bengal zones based on literature
# ─────────────────────────────────────────────────────────────
REGION_PROFILES = {
    "Andaman_Sea_North": {
        "temp":     (28.5, 0.8),   # (mean, sigma)
        "salinity": (32.5, 0.6),
        "do":       (6.8,  0.4),   # dissolved O2 mg/L
        "ph":       (8.05, 0.04),
        "current":  (0.14, 0.05),  # m/s
        "turbidity":(3.5,  1.2),
        "drift_period": 3600,      # oscillation period (s) — tidal simulation
    },
    "Andaman_Sea_South": {
        "temp":     (29.2, 0.9),
        "salinity": (33.0, 0.7),
        "do":       (6.5,  0.5),
        "ph":       (8.02, 0.05),
        "current":  (0.18, 0.06),
        "turbidity":(2.8,  1.0),
        "drift_period": 4200,
    },
    "Bay_Central_East": {
        "temp":     (27.8, 1.0),
        "salinity": (31.0, 1.2),
        "do":       (5.9,  0.6),
        "ph":       (7.95, 0.06),
        "current":  (0.20, 0.07),
        "turbidity":(5.2,  2.0),
        "drift_period": 5400,
    },
    "Bay_Northern_Coast": {
        "temp":     (26.5, 1.2),
        "salinity": (28.0, 2.0),   # more freshwater influence
        "do":       (5.2,  0.7),
        "ph":       (7.88, 0.07),
        "current":  (0.25, 0.08),
        "turbidity":(12.0, 4.0),   # higher near river deltas
        "drift_period": 7200,
    },
    "Bay_Offshore_Deep": {
        "temp":     (28.0, 0.6),
        "salinity": (34.0, 0.5),   # more oceanic
        "do":       (7.2,  0.3),
        "ph":       (8.10, 0.03),
        "current":  (0.10, 0.04),
        "turbidity":(1.5,  0.6),
        "drift_period": 2800,
    },
}

# ─────────────────────────────────────────────────────────────
# SENSOR NODE CLASS
# ─────────────────────────────────────────────────────────────
class SensorNode:
    """
    Represents a single virtual IoT sensor node.
    Maintains rolling buffers for imputation and tracks
    fault state independently per sensor.
    """
    VARIABLES = ["temperature", "salinity", "dissolved_oxygen",
                 "ph", "current_speed", "turbidity"]

    def __init__(self, meta: dict):
        self.name      = meta["name"]
        self.region    = meta["region"]
        self.lat       = meta["lat"]
        self.lon       = meta["lon"]
        self.token     = meta["token"]
        self.index     = meta["index"]
        self.profile   = REGION_PROFILES[self.region]

        # Rolling buffers per variable (for imputation)
        self.buffers: dict[str, deque] = {
            v: deque(maxlen=BUFFER_LEN) for v in self.VARIABLES
        }

        # Fault tracking per variable
        self.fault_ticks: dict[str, int] = {v: 0 for v in self.VARIABLES}
        self.fault_type:  dict[str, str] = {v: "none" for v in self.VARIABLES}
        self.stuck_val:   dict[str, float] = {}

        # Phase offset for tidal drift (unique per node)
        self.phase = random.uniform(0, 2 * math.pi)
        self.t0    = time.time()

    # ── drift component (slow tidal oscillation) ──────────────
    def _drift(self, variable: str) -> float:
        elapsed = time.time() - self.t0
        period  = self.profile["drift_period"]
        amp_map = {
            "temperature": 0.3,
            "salinity":    0.2,
            "dissolved_oxygen": 0.15,
            "ph":          0.01,
            "current_speed": 0.03,
            "turbidity":   0.5,
        }
        amp = amp_map.get(variable, 0.1)
        return amp * math.sin(2 * math.pi * elapsed / period + self.phase)

    # ── raw reading (before fault / dropout logic) ────────────
    def _raw_reading(self, variable: str) -> float:
        key_map = {
            "temperature":       "temp",
            "salinity":          "salinity",
            "dissolved_oxygen":  "do",
            "ph":                "ph",
            "current_speed":     "current",
            "turbidity":         "turbidity",
        }
        mean, sigma = self.profile[key_map[variable]]
        raw = random.gauss(mean, sigma) + self._drift(variable)
        # physical clamps
        clamps = {
            "temperature":       (15.0, 40.0),
            "salinity":          (0.0,  45.0),
            "dissolved_oxygen":  (0.0,  12.0),
            "ph":                (6.5,  9.5),
            "current_speed":     (0.0,   2.0),
            "turbidity":         (0.0, 200.0),
        }
        lo, hi = clamps[variable]
        return round(max(lo, min(hi, raw)), 3)

    # ── impute a missing value ─────────────────────────────────
    def _impute(self, variable: str) -> float:
        buf = list(self.buffers[variable])
        if buf:
            return round(buf[-1], 3)          # forward-fill (last known)
        mean, _ = self.profile[{              # else median from profile
            "temperature":       "temp",
            "salinity":          "salinity",
            "dissolved_oxygen":  "do",
            "ph":                "ph",
            "current_speed":     "current",
            "turbidity":         "turbidity",
        }[variable]]
        return round(mean, 3)

    # ── generate one telemetry payload ────────────────────────
    def generate(self) -> dict:
        payload      = {}
        missing_vars = []

        for var in self.VARIABLES:
            # ── check / advance fault state ──────────────────
            if self.fault_ticks[var] > 0:
                self.fault_ticks[var] -= 1
                ftype = self.fault_type[var]
                if ftype == "dropout":
                    reading = None
                elif ftype == "stuck":
                    reading = self.stuck_val.get(var, self._impute(var))
                elif ftype == "spike":
                    mean, sigma = self.profile.get(
                        {"temperature":"temp","salinity":"salinity",
                         "dissolved_oxygen":"do","ph":"ph",
                         "current_speed":"current","turbidity":"turbidity"}[var],
                        (1, 0.1)
                    )
                    reading = round(mean * random.uniform(2.5, 4.0), 3)
                else:
                    reading = self._raw_reading(var)
            else:
                # ── random fault onset ────────────────────────
                if random.random() < SENSOR_FAULT_PROB:
                    ftype = random.choice(["dropout", "stuck", "spike"])
                    dur   = random.randint(*FAULT_DURATION)
                    self.fault_ticks[var] = dur
                    self.fault_type[var]  = ftype
                    self.stuck_val[var]   = self._raw_reading(var)
                    reading = None if ftype == "dropout" else self._raw_reading(var)
                elif random.random() < DROPOUT_PROB:
                    reading = None
                else:
                    reading = self._raw_reading(var)

            # ── missing-value handling ────────────────────────
            if reading is None:
                missing_vars.append(var)
                reading = self._impute(var)
                payload[f"{var}_imputed"] = True
            else:
                self.buffers[var].append(reading)   # update buffer only on real readings
                payload[f"{var}_imputed"] = False

            payload[var] = reading

        # ── metadata ─────────────────────────────────────────
        payload["latitude"]       = self.lat
        payload["longitude"]      = self.lon
        payload["region"]         = self.region
        payload["missing_count"]  = len(missing_vars)
        payload["data_quality"]   = round(1.0 - len(missing_vars) / len(self.VARIABLES), 2)
        payload["ts"]             = int(time.time() * 1000)

        return payload, missing_vars


# ─────────────────────────────────────────────────────────────
# MQTT HELPER
# ─────────────────────────────────────────────────────────────
def make_client(token: str, host: str, port: int) -> mqtt.Client:
    client = mqtt.Client(client_id=f"sim_{token[:8]}")

    def on_connect(client, userdata, flags, rc):
        print("Connected with result code:", rc)

    client.on_connect = on_connect   # ✅ FIXED (outside function)

    client.username_pw_set(token)
    client.connect(host, port, keepalive=60)
    client.loop_start()

    return client

# ─────────────────────────────────────────────────────────────
# CONSOLE DASHBOARD
# ─────────────────────────────────────────────────────────────
def _color_value(value, lo_warn, hi_warn, lo_crit, hi_crit):
    if value < lo_crit or value > hi_crit:
        return Fore.RED
    if value < lo_warn or value > hi_warn:
        return Fore.YELLOW
    return Fore.GREEN

def render_dashboard(nodes: list["SensorNode"], payloads: list[dict], tick: int):
    os.system("cls" if os.name == "nt" else "clear")
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"{Fore.CYAN}{'═'*90}")
    print(f"{Fore.CYAN}  🌊  AQUACULTURE IoT SIMULATOR  |  Tick #{tick}  |  {now}  |  {len(nodes)} nodes")
    print(f"{Fore.CYAN}{'═'*90}")
    print(f"  {'Node':<32} {'Temp°C':>7} {'Sal PSU':>8} {'DO mg/L':>8} {'pH':>7} "
          f"{'Curr m/s':>9} {'Turb NTU':>9} {'DQ%':>5}")
    print(f"  {'-'*85}")

    region_prev = None
    for node, pl in zip(nodes, payloads):
        if node.region != region_prev:
            print(f"\n  {Fore.CYAN}{Style.BRIGHT}▶ {node.region.replace('_',' ')}{Style.RESET_ALL}")
            region_prev = node.region

        t_col = _color_value(pl["temperature"],      26, 31, 20, 36)
        s_col = _color_value(pl["salinity"],          28, 36, 10, 42)
        d_col = _color_value(pl["dissolved_oxygen"],  5.0, 9, 3.0, 11)
        p_col = _color_value(pl["ph"],               7.8, 8.3, 7.2, 9.0)
        c_col = _color_value(pl["current_speed"],    0.05, 0.3, 0.0, 1.5)
        dq    = pl["data_quality"]
        dq_c  = Fore.GREEN if dq >= 0.9 else Fore.YELLOW if dq >= 0.7 else Fore.RED
        miss  = f"{Fore.RED}[{pl['missing_count']} imp]{Style.RESET_ALL}" if pl["missing_count"] else ""

        short = node.name[-22:]
        print(
            f"  {short:<22} "
            f"{t_col}{pl['temperature']:>7.2f}{Style.RESET_ALL} "
            f"{s_col}{pl['salinity']:>8.2f}{Style.RESET_ALL} "
            f"{d_col}{pl['dissolved_oxygen']:>8.2f}{Style.RESET_ALL} "
            f"{p_col}{pl['ph']:>7.3f}{Style.RESET_ALL} "
            f"{c_col}{pl['current_speed']:>9.3f}{Style.RESET_ALL} "
            f"{pl['turbidity']:>9.2f} "
            f"{dq_c}{dq*100:>5.1f}%{Style.RESET_ALL} {miss}"
        )

    print(f"\n{Fore.CYAN}{'─'*90}")
    print(f"  Publishing every {PUBLISH_INTERVAL}s  |  "
          f"Dropout prob {DROPOUT_PROB*100:.0f}%  |  "
          f"Fault prob {SENSOR_FAULT_PROB*100:.0f}%  |  "
          f"Press Ctrl+C to stop")
    print(f"{Fore.CYAN}{'═'*90}{Style.RESET_ALL}")


# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────
def main():
    if not os.path.exists(TOKENS_FILE):
        print(f"❌  {TOKENS_FILE} not found.  Run: python provision_devices.py first.")
        sys.exit(1)

    with open(TOKENS_FILE) as f:
        device_metas = json.load(f)

    if len(device_metas) == 0:
        print("❌  No devices in token file.")
        sys.exit(1)

    print(f"📡  Initialising {len(device_metas)} sensor nodes...")
    nodes = [SensorNode(m) for m in device_metas]

    print(f"🔌  Connecting to ThingsBoard MQTT at {THINGSBOARD_HOST}:{MQTT_PORT}...")
    clients = []
    for node in nodes:
        try:
            c = make_client(node.token, THINGSBOARD_HOST, MQTT_PORT)
            clients.append(c)
        except Exception as e:
            print(f"  ⚠️  {node.name}: MQTT connect failed — {e}")
            clients.append(None)

    connected = sum(1 for c in clients if c is not None)
    print(f"✅  {connected}/{len(nodes)} nodes connected.\n")
    print("▶  Starting simulation loop... (Ctrl+C to stop)\n")
    time.sleep(2)

    tick = 0
    try:
        while True:
            tick += 1
            payloads = []
            for node, client in zip(nodes, clients):
                pl, _missing = node.generate()
                payloads.append(pl)
                if client is not None:
                    topic = "v1/devices/me/telemetry"
                    client.publish(topic, json.dumps(pl))

            render_dashboard(nodes, payloads, tick)
            time.sleep(PUBLISH_INTERVAL)

    except KeyboardInterrupt:
        print("\n\n🛑  Stopping simulation...")
        for c in clients:
            if c:
                c.loop_stop()
                c.disconnect()
        print("✅  All connections closed.")

if __name__ == "__main__":
    main()
