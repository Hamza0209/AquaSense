# AquaSense — Virtual IoT-ANFIS Marine Aquaculture Intelligence System

Real-time aquaculture site suitability scoring system for the Bay of Bengal 
using ANFIS and virtual IoT sensor nodes.

**Research paper accepted at ICSICE 2026 (Scopus indexed)**

## Tech Stack
Python · ANFIS · ThingsBoard · Docker · MQTT · Flask · Leaflet.js

## Project Structure
aquaculture/
├── docker-compose.yml
├── iot/
│   ├── provision_devices.py
│   └── sensor_simulator.py
├── anfis/
│   └── pretrain_anfis.py
├── platform/
│   └── scoring_engine.py
└── dashboard/
    └── app.py

## Setup & Run

### One-time setup
```bash
# 1. Start ThingsBoard
docker compose up -d

# 2. Provision 50 devices
cd iot && python provision_devices.py

# 3. Train ANFIS models
cd anfis && python pretrain_anfis.py --synthetic
```

### Every session (3 terminals)
```bash
# Terminal 1 — Sensor simulator
cd iot && python sensor_simulator.py

# Terminal 2 — Scoring engine
cd platform && python scoring_engine.py

# Terminal 3 — Dashboard
cd dashboard && python app.py
```

Open **http://localhost:5000** → login: `admin / aqua2024`

## Features
- 50 virtual IoT sensor nodes across 5 Bay of Bengal regions
- Real-time ANFIS suitability scoring for Cobia, Striped Catfish and Prawns
- Interactive Leaflet.js map with Top-N site filtering
- Species-specific remediation guidance for unsuitable locations
- Role-based login (Admin / Operator / Viewer)