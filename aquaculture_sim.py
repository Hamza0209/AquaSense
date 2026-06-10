

import paho.mqtt.client as mqtt
import time
import random
import json

# ==========================================
# CONFIGURATION
# ==========================================
THINGSBOARD_HOST = 'localhost' 
PORT = 1883

# ------------------------------------------
# PASTE YOUR COPIED TOKENS HERE
# ------------------------------------------
REGION_TOKENS = [
    "8k0PWznOVLS0VAXbbhAB",  
    "EeisLZnLdBtatqWtzyee",
    "3KRt84TsHWZBB4dD9Itw",
    "NrOswWpHYIh2jNzdz2Kt",
    "o8EarLSBI2Y615UwWtVt"
]

# ==========================================
# 5 REGION PROFILES (The "Parameter Sets")
# ==========================================
# We define a "Target" (Mean) for each region. 
# The code will generate random numbers around these targets.

profiles = [
    # Region 1: OPTIMAL (Perfect for Cobia)
    {
        "name": "Region 1 (Optimal)",
        "base": {"temp": 27.0, "ph": 7.8, "do": 7.5, "salinity": 32.0, "turbidity": 2.0}
    },
    # Region 2: HIGH TEMPERATURE (Stress)
    {
        "name": "Region 2 (High Temp)",
        "base": {"temp": 34.0, "ph": 7.6, "do": 5.0, "salinity": 33.0, "turbidity": 3.5}
    },
    # Region 3: LOW OXYGEN (Hypoxia Risk)
    {
        "name": "Region 3 (Low Oxygen)",
        "base": {"temp": 28.0, "ph": 7.2, "do": 3.2, "salinity": 31.0, "turbidity": 4.0}
    },
    # Region 4: HIGH SALINITY (Brine/Evaporation)
    {
        "name": "Region 4 (High Salinity)",
        "base": {"temp": 29.0, "ph": 8.1, "do": 6.0, "salinity": 42.0, "turbidity": 1.5}
    },
    # Region 5: HIGH TURBIDITY (Polluted/Runoff)
    {
        "name": "Region 5 (High Turbidity)",
        "base": {"temp": 26.5, "ph": 7.5, "do": 5.8, "salinity": 25.0, "turbidity": 65.0}
    }
]

# ==========================================
# MQTT CLIENT SETUP
# ==========================================
clients = []

print("Connecting to ThingsBoard...")

for i in range(5):
    client = mqtt.Client()
    # Set the token for this specific region
    client.username_pw_set(REGION_TOKENS[i])
    
    try:
        client.connect(THINGSBOARD_HOST, PORT, 60)
        client.loop_start()  # Run in background
        clients.append(client)
        print(f" -> Connected: {profiles[i]['name']}")
    except Exception as e:
        print(f" -> Failed to connect {profiles[i]['name']}: {e}")

print("\nStarting Simulation... (Press Ctrl+C to Stop)\n")

# ==========================================
# MAIN SIMULATION LOOP
# ==========================================
try:
    while True:
        for i, profile in enumerate(profiles):
            base = profile['base']
            
            # GENERATE RANDOM DATA
            # We use 'random.gauss(mean, sigma)' for realistic bell-curve noise.
            # This ensures EVERY parameter is random every time.
            
            simulated_data = {
                "temperature": round(random.gauss(base['temp'], 0.5), 2),      # +/- 0.5 deg fluctuation
                "ph":          round(random.gauss(base['ph'], 0.1), 2),        # +/- 0.1 pH fluctuation
                "dissolved_oxygen": round(random.gauss(base['do'], 0.3), 2),   # +/- 0.3 mg/L fluctuation
                "salinity":    round(random.gauss(base['salinity'], 0.8), 2),  # +/- 0.8 ppt fluctuation
                "turbidity":   round(random.gauss(base['turbidity'], 2.0), 2)  # +/- 2.0 NTU fluctuation
            }

            # Publish to ThingsBoard
            clients[i].publish("v1/devices/me/telemetry", json.dumps(simulated_data))
            
            # Print to console so you can see it working
            print(f"[{profile['name']}] Temp:{simulated_data['temperature']} | Sal:{simulated_data['salinity']} | DO:{simulated_data['dissolved_oxygen']}")

        print("-" * 60)
        time.sleep(5)  # Wait 5 seconds before next batch

except KeyboardInterrupt:
    print("\nStopping Simulation...")
    for client in clients:
        client.loop_stop()
        client.disconnect()



