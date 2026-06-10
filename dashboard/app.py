#!/usr/bin/env python3
"""
dashboard/app.py  —  AquaSense v3
==================================
Shows ALL 50 sensor nodes on the Bay of Bengal map as individual
candidate aquaculture locations. User can filter to Top-N best
sites per species using a slider.

Run:
    pip install flask flask-cors requests
    python dashboard/app.py
    Open: http://localhost:5000
"""

from flask import Flask, jsonify, render_template_string, request, session, redirect, url_for
from flask_cors import CORS
import requests, json, os, time, pickle, logging
from functools import wraps

TB_URL       = "http://localhost:8080"
TENANT_EMAIL = "tenant@thingsboard.org"
TENANT_PASS  = "tenant"
TOKENS_FILE  = "../iot/device_tokens.json"
MODEL_DIR    = "../anfis/models"
PORT         = 5000
SECRET_KEY   = "aquasense-secret-2024"

DEMO_USERS = {
    "admin":    {"password": "aqua2024",  "role": "Admin",    "name": "Admin"},
    "operator": {"password": "ops2024",   "role": "Operator", "name": "Operator"},
    "viewer":   {"password": "view2024",  "role": "Viewer",   "name": "Viewer"},
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s")
log = logging.getLogger(__name__)
app = Flask(__name__)
app.secret_key = SECRET_KEY
CORS(app)

# ── ThingsBoard auth ────────────────────────────────────────
_jwt = {"token": None, "expiry": 0}
def get_jwt():
    if time.time() < _jwt["expiry"] - 60:
        return _jwt["token"]
    try:
        r = requests.post(f"{TB_URL}/api/auth/login",
                          json={"username": TENANT_EMAIL, "password": TENANT_PASS}, timeout=8)
        r.raise_for_status()
        _jwt["token"]  = r.json()["token"]
        _jwt["expiry"] = time.time() + 7200
    except Exception as e:
        log.warning(f"TB auth failed: {e}")
    return _jwt["token"]

def tb_hdr():
    return {"X-Authorization": f"Bearer {get_jwt()}", "Content-Type": "application/json"}

# ── Device registry ─────────────────────────────────────────
tokens_path = os.path.join(os.path.dirname(__file__), TOKENS_FILE)
DEVICES = []
if os.path.exists(tokens_path):
    with open(tokens_path) as f:
        DEVICES = json.load(f)
    log.info(f"Loaded {len(DEVICES)} devices.")
else:
    log.warning("device_tokens.json not found.")

# ── Auth decorator ──────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def dec(*args, **kw):
        if "user" not in session:
            return redirect(url_for("login"))
        return f(*args, **kw)
    return dec

# ── Routes ──────────────────────────────────────────────────
@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        u = request.form.get("username", "").strip().lower()
        p = request.form.get("password", "").strip()
        if u in DEMO_USERS and DEMO_USERS[u]["password"] == p:
            session.update(user=u, name=DEMO_USERS[u]["name"], role=DEMO_USERS[u]["role"])
            return redirect(url_for("dashboard"))
        error = "Invalid credentials"
    return render_template_string(LOGIN_HTML, error=error)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/")
@login_required
def dashboard():
    return render_template_string(DASHBOARD_HTML,
        user=session.get("name"), role=session.get("role"))

@app.route("/api/sites")
@login_required
def api_sites():
    """Return all 50 sensor nodes with their latest telemetry and ANFIS scores."""
    TELE_KEYS = "temperature,salinity,dissolved_oxygen,ph,current_speed,data_quality"
    SCORE_KEYS = "score_cobia,score_striped_catfish,score_prawns,best_species,best_score,suitability_grade"
    results = []
    for dev in DEVICES:
        entry = {
            "index":  dev["index"],
            "name":   dev["name"],
            "region": dev["region"],
            "lat":    dev["lat"],
            "lon":    dev["lon"],
        }
        try:
            r = requests.get(
                f"{TB_URL}/api/plugins/telemetry/DEVICE/{dev['device_id']}"
                f"/values/timeseries?keys={TELE_KEYS}",
                headers=tb_hdr(), timeout=5)
            if r.status_code == 200:
                for k, v in r.json().items():
                    try:    entry[k] = float(v[0]["value"])
                    except: entry[k] = v[0]["value"]

            r2 = requests.get(
                f"{TB_URL}/api/plugins/telemetry/DEVICE/{dev['device_id']}"
                f"/values/attributes/SERVER_SCOPE?keys={SCORE_KEYS}",
                headers=tb_hdr(), timeout=5)
            if r2.status_code == 200:
                for item in r2.json():
                    entry[item["key"]] = item["value"]
        except Exception as e:
            entry["error"] = str(e)
        results.append(entry)
    return jsonify(results)

@app.route("/api/health")
def api_health():
    return jsonify({"status": "ok", "devices": len(DEVICES)})

# ══════════════════════════════════════════════════════════════
LOGIN_HTML = r"""<!DOCTYPE html><html lang="en"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AquaSense — Sign In</title>
<link href="https://fonts.googleapis.com/css2?family=Syne:wght@400;700;800&family=DM+Sans:wght@300;400;500&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box;margin:0;padding:0}
:root{--bg:#050d18;--surface:#0b1628;--accent:#00e5a0;--text:#e8f4f8;--muted:#4a7090;--border:#0f2540;--danger:#ff4d6d}
body{background:var(--bg);color:var(--text);font-family:'DM Sans',sans-serif;min-height:100vh;display:flex;align-items:center;justify-content:center}
.bg-grid{position:fixed;inset:0;background-image:linear-gradient(rgba(0,229,160,.03) 1px,transparent 1px),linear-gradient(90deg,rgba(0,229,160,.03) 1px,transparent 1px);background-size:48px 48px;pointer-events:none}
.card{background:var(--surface);border:1px solid var(--border);border-radius:20px;padding:48px 44px;width:420px;position:relative;animation:fadeUp .5s ease both}
@keyframes fadeUp{from{opacity:0;transform:translateY(20px)}to{opacity:1;transform:translateY(0)}}
.logo{font-family:'Syne',sans-serif;font-size:28px;font-weight:800;letter-spacing:-1px;margin-bottom:6px}
.logo span{color:var(--accent)}
.tagline{color:var(--muted);font-size:13px;margin-bottom:36px}
label{display:block;font-size:11px;font-weight:500;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin-bottom:6px}
input{width:100%;background:#0a1a2e;border:1px solid var(--border);border-radius:10px;padding:14px 16px;color:var(--text);font-family:'DM Sans',sans-serif;font-size:15px;margin-bottom:20px;outline:none;transition:border-color .2s}
input:focus{border-color:var(--accent)}
.btn{width:100%;background:var(--accent);color:#030d18;border:none;border-radius:10px;padding:15px;font-family:'Syne',sans-serif;font-size:15px;font-weight:700;cursor:pointer;transition:opacity .15s}
.btn:hover{opacity:.88}
.error{background:rgba(255,77,109,.1);border:1px solid rgba(255,77,109,.3);border-radius:8px;padding:10px 14px;font-size:13px;color:var(--danger);margin-bottom:20px}
.hints{margin-top:28px;border-top:1px solid var(--border);padding-top:20px;font-size:12px;color:var(--muted)}
.hints table{width:100%;border-collapse:collapse}
.hints td{padding:4px 8px}
.hints td:first-child{color:var(--accent);font-family:monospace}
.wave{position:absolute;bottom:0;left:0;right:0;height:3px;border-radius:0 0 20px 20px;background:linear-gradient(90deg,var(--accent),#0ea5e9)}
</style></head><body>
<div class="bg-grid"></div>
<div class="card"><div class="wave"></div>
  <div class="logo">Aqua<span>Sense</span></div>
  <div class="tagline">Bay of Bengal — Aquaculture Site Intelligence</div>
  {% if error %}<div class="error">{{ error }}</div>{% endif %}
  <form method="POST">
    <label>Username</label>
    <input type="text" name="username" placeholder="Enter username" required>
    <label>Password</label>
    <input type="password" name="password" placeholder="Enter password" required>
    <button type="submit" class="btn">Sign In</button>
  </form>
  <div class="hints">
    <table>
      <tr><td>admin</td><td>aqua2024</td><td style="color:#4a7090">Full access</td></tr>
      <tr><td>operator</td><td>ops2024</td><td style="color:#4a7090">Operations</td></tr>
      <tr><td>viewer</td><td>view2024</td><td style="color:#4a7090">Read-only</td></tr>
    </table>
  </div>
</div></body></html>"""


# ══════════════════════════════════════════════════════════════
DASHBOARD_HTML = r"""<!DOCTYPE html><html lang="en"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AquaSense — Site Suitability</title>
<link href="https://fonts.googleapis.com/css2?family=Syne:wght@400;600;700;800&family=DM+Sans:wght@300;400;500&family=DM+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css">
<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
*{box-sizing:border-box;margin:0;padding:0}
:root{
  --bg:#050d18;--surface:#0b1628;--card:#0f1e35;
  --border:#0f2540;--border2:#1a3558;
  --accent:#00e5a0;--accent2:#0ea5e9;--warn:#f59e0b;--danger:#ff4d6d;
  --text:#e8f4f8;--muted:#4a7090;
  --mono:'DM Mono',monospace;--display:'Syne',sans-serif;--body:'DM Sans',sans-serif;
}
html,body{height:100%;background:var(--bg);color:var(--text);font-family:var(--body);overflow:hidden}

/* topbar */
.topbar{height:54px;display:flex;align-items:center;justify-content:space-between;
  padding:0 20px;background:var(--surface);border-bottom:1px solid var(--border);
  position:fixed;top:0;left:0;right:0;z-index:300;gap:16px}
.logo{font-family:var(--display);font-size:19px;font-weight:800;letter-spacing:-.5px;white-space:nowrap}
.logo span{color:var(--accent)}
.topbar-center{flex:1;display:flex;align-items:center;justify-content:center;gap:10px}
.topbar-right{display:flex;align-items:center;gap:14px;flex-shrink:0}
.live-dot{width:7px;height:7px;border-radius:50%;background:var(--accent);animation:pulse 1.6s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}
.ts-lbl{font-size:10px;color:var(--muted);font-family:var(--mono)}
.user-lbl{font-size:12px;color:var(--muted)}
.user-lbl strong{color:var(--text);font-weight:500}
a.signout{font-size:11px;color:var(--muted);text-decoration:none;border:1px solid var(--border2);border-radius:6px;padding:4px 10px;transition:all .15s}
a.signout:hover{border-color:var(--danger);color:var(--danger)}

/* layout */
.layout{position:fixed;top:54px;left:0;right:0;bottom:0;display:grid;grid-template-columns:300px 1fr 340px;overflow:hidden}

/* LEFT panel */
.left{background:var(--surface);border-right:1px solid var(--border);display:flex;flex-direction:column;overflow:hidden}
.lsec{padding:14px 16px;border-bottom:1px solid var(--border);flex-shrink:0}
.slabel{font-size:10px;font-weight:500;letter-spacing:.1em;text-transform:uppercase;color:var(--muted);margin-bottom:9px}

/* species tabs */
.sp-tabs{display:flex;gap:5px;margin-bottom:0}
.sp-tab{flex:1;padding:8px 4px;border-radius:8px;font-size:12px;font-weight:500;
  cursor:pointer;border:1px solid var(--border2);color:var(--muted);
  background:transparent;font-family:var(--body);text-align:center;transition:all .15s}
.sp-tab.active{background:var(--accent);border-color:var(--accent);color:#050d18;font-weight:700}
.sp-tab:hover:not(.active){border-color:var(--accent);color:var(--accent)}

/* top-N slider */
.slider-row{display:flex;align-items:center;gap:10px;margin-top:4px}
.slider-row input[type=range]{flex:1;accent-color:var(--accent);height:4px}
.slider-val{font-family:var(--mono);font-size:13px;color:var(--accent);min-width:28px;text-align:right}

/* show-all toggle */
.toggle-row{display:flex;align-items:center;justify-content:space-between;margin-top:8px;font-size:12px;color:var(--muted)}
.tog{position:relative;width:34px;height:18px;flex-shrink:0}
.tog input{opacity:0;width:0;height:0;position:absolute}
.tog-track{position:absolute;inset:0;background:var(--border2);border-radius:9px;cursor:pointer;transition:background .2s}
.tog input:checked+.tog-track{background:var(--accent)}
.tog-thumb{position:absolute;top:2px;left:2px;width:14px;height:14px;background:#fff;border-radius:50%;transition:transform .2s;pointer-events:none}
.tog input:checked~.tog-thumb{transform:translateX(16px)}

/* fleet stats */
.stat-grid{display:grid;grid-template-columns:1fr 1fr;gap:7px}
.scard{background:var(--card);border-radius:9px;padding:11px;border:1px solid var(--border)}
.sval{font-family:var(--mono);font-size:20px;color:var(--accent)}
.slbl2{font-size:10px;color:var(--muted);margin-top:2px}

/* top sites list */
.site-list{flex:1;overflow-y:auto;padding:8px}
.site-item{border-radius:8px;padding:10px 12px 10px 14px;cursor:pointer;
  border:1px solid transparent;margin-bottom:4px;transition:all .15s;position:relative;overflow:hidden}
.site-item:hover,.site-item.sel{background:var(--card);border-color:var(--border2)}
.site-bar{position:absolute;left:0;top:0;bottom:0;width:3px;border-radius:3px 0 0 3px}
.site-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:4px}
.site-rank{font-size:10px;font-weight:700;color:var(--muted);min-width:22px}
.site-name{font-size:12px;font-weight:500;flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.site-score{font-family:var(--mono);font-size:13px;font-weight:700}
.site-meta{font-size:10px;color:var(--muted);display:flex;gap:8px}

/* MAP */
#map{height:100%}

/* RIGHT panel */
.right{background:var(--surface);border-left:1px solid var(--border);display:flex;flex-direction:column;overflow:hidden}
.rpanel-empty{display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;color:var(--muted);text-align:center;gap:10px;font-size:13px;padding:20px}
.rpanel-body{overflow-y:auto;flex:1;padding:16px}
.rph{padding:14px 16px 11px;border-bottom:1px solid var(--border);flex-shrink:0;display:flex;align-items:flex-start;justify-content:space-between}
.rpt{font-family:var(--display);font-size:14px;font-weight:700}
.rps{font-size:11px;color:var(--muted);margin-top:2px}
.xbtn{background:none;border:none;cursor:pointer;color:var(--muted);font-size:17px;padding:2px 5px;border-radius:5px;transition:color .15s}
.xbtn:hover{color:var(--danger)}

/* detail cards */
.prow{display:flex;align-items:center;justify-content:space-between;padding:8px 0;border-bottom:1px solid var(--border);font-size:12px}
.prow:last-child{border-bottom:none}
.pname{color:var(--muted)}
.pval{font-family:var(--mono);font-weight:500}
.grade-pill{display:inline-block;padding:2px 10px;border-radius:10px;font-family:var(--mono);font-size:11px;font-weight:600}
.score-bar-wrap{margin:12px 0}
.score-bar-bg{height:6px;border-radius:3px;background:var(--border);overflow:hidden;margin-top:4px}
.score-bar-fill{height:100%;border-radius:3px;transition:width .5s}
.sp-scores{display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px;margin:12px 0}
.sp-card{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:9px;text-align:center}
.sp-name{font-size:9px;color:var(--muted);margin-bottom:4px;text-transform:uppercase;letter-spacing:.06em}
.sp-val{font-family:var(--mono);font-size:14px;font-weight:600}
.alert-strip{padding:8px 12px;border-radius:8px;font-size:11px;margin-bottom:10px;display:flex;align-items:center;gap:6px}

::-webkit-scrollbar{width:4px}
::-webkit-scrollbar-thumb{background:var(--border2);border-radius:2px}

.leaflet-popup-content-wrapper{background:var(--surface)!important;border:1px solid var(--border2)!important;border-radius:12px!important;box-shadow:0 8px 32px rgba(0,0,0,.6)!important}
.leaflet-popup-content{color:var(--text)!important;font-family:'DM Sans',sans-serif!important;font-size:13px!important;margin:13px 15px!important}
.leaflet-popup-tip{background:var(--surface)!important}
</style></head><body>

<div class="topbar">
  <div class="logo">Aqua<span>Sense</span> <span style="font-size:12px;color:var(--muted);font-family:var(--mono);font-weight:400">Bay of Bengal</span></div>
  <div class="topbar-center">
    <div class="live-dot"></div>
    <span class="ts-lbl" id="ts">--:--:--</span>
    <span class="ts-lbl" id="node-count" style="color:var(--text)">— sites</span>
  </div>
  <div class="topbar-right">
    <span class="user-lbl"><strong>{{ user }}</strong> · {{ role }}</span>
    <a href="/logout" class="signout">Sign out</a>
  </div>
</div>

<div class="layout">
  <!-- LEFT -->
  <div class="left">
    <div class="lsec">
      <div class="slabel">Species</div>
      <div class="sp-tabs">
        <button class="sp-tab active" onclick="setSp('cobia',this)">Cobia</button>
        <button class="sp-tab" onclick="setSp('striped_catfish',this)">Catfish</button>
        <button class="sp-tab" onclick="setSp('prawns',this)">Prawns</button>
      </div>
    </div>

    <div class="lsec">
      <div class="slabel">Top locations</div>
      <div class="slider-row">
        <span style="font-size:11px;color:var(--muted)">Show top</span>
        <input type="range" id="topN" min="1" max="50" value="10" oninput="setTopN(this.value)">
        <span class="slider-val" id="topN-val">10</span>
      </div>
      <div class="toggle-row">
        <span>Show all 50 sites</span>
        <label class="tog">
          <input type="checkbox" id="showAll" onchange="render()">
          <div class="tog-track"></div>
          <div class="tog-thumb"></div>
        </label>
      </div>
    </div>

    <div class="lsec">
      <div class="slabel">Fleet summary</div>
      <div class="stat-grid">
        <div class="scard"><div class="sval" id="fs-total">—</div><div class="slbl2">Total sites</div></div>
        <div class="scard"><div class="sval" id="fs-top">—</div><div class="slbl2">Top N shown</div></div>
        <div class="scard"><div class="sval" id="fs-mean">—</div><div class="slbl2">Mean score</div></div>
        <div class="scard"><div class="sval" id="fs-best">—</div><div class="slbl2">Best score</div></div>
      </div>
    </div>

    <div class="slabel" style="padding:12px 16px 4px">Ranked sites</div>
    <div class="site-list" id="site-list"></div>
  </div>

  <!-- MAP -->
  <div id="map"></div>

  <!-- RIGHT -->
  <div class="right" id="right-panel">
    <div class="rpanel-empty" id="rpanel-empty">
      <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1" opacity=".2"><circle cx="12" cy="10" r="4"/><path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7z"/></svg>
      <div>Click any site on the map<br>or from the ranked list</div>
    </div>
    <div id="rpanel-content" style="display:none;flex-direction:column;height:100%"></div>
  </div>
</div>

<script>
const map = L.map('map',{zoomControl:true,attributionControl:false}).setView([15,89],5);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:18}).addTo(map);

let allSites = [];
let markers  = {};
let selIdx   = null;
let curSp    = 'cobia';
let topN     = 10;

function spKey(sp){ return 'score_' + sp; }

function scoreColor(s){
  if(s >= 0.75) return '#00e5a0';
  if(s >= 0.55) return '#0ea5e9';
  if(s >= 0.35) return '#f59e0b';
  return '#ff4d6d';
}

function gradeLabel(s){
  if(s >= 0.75) return 'Excellent';
  if(s >= 0.55) return 'Good';
  if(s >= 0.35) return 'Marginal';
  return 'Unsuitable';
}

function setSp(sp, btn){
  curSp = sp;
  document.querySelectorAll('.sp-tab').forEach(t=>t.classList.remove('active'));
  btn.classList.add('active');
  render();
}

function setTopN(v){
  topN = parseInt(v);
  document.getElementById('topN-val').textContent = v;
  render();
}

async function fetchData(){
  try{
    const r = await fetch('/api/sites');
    allSites = await r.json();
    render();
    document.getElementById('ts').textContent = new Date().toLocaleTimeString();
  } catch(e){ console.warn('Fetch error', e); }
}

function render(){
  const key = spKey(curSp);
  const showAll = document.getElementById('showAll').checked;

  // Sort by current species score descending
  const sorted = [...allSites]
    .filter(s => s[key] !== undefined)
    .sort((a,b) => (b[key]||0) - (a[key]||0));

  const topSet = new Set(sorted.slice(0, topN).map(s=>s.index));
  const displayed = showAll ? sorted : sorted.slice(0, topN);

  // Stats
  const scores = sorted.map(s => s[key]||0);
  document.getElementById('fs-total').textContent = sorted.length;
  document.getElementById('fs-top').textContent   = topN;
  document.getElementById('fs-mean').textContent  = scores.length ? (scores.reduce((a,b)=>a+b,0)/scores.length).toFixed(3) : '—';
  document.getElementById('fs-best').textContent  = scores.length ? scores[0].toFixed(3) : '—';
  document.getElementById('node-count').textContent = `${displayed.length} / ${sorted.length} sites`;

  // Clear old markers
  Object.values(markers).forEach(m => map.removeLayer(m));
  markers = {};

  // Draw markers for displayed sites
  displayed.forEach((site, i) => {
    const score = site[key] || 0;
    const isTop = topSet.has(site.index);
    const rank  = isTop ? sorted.findIndex(s=>s.index===site.index)+1 : null;
    const col   = scoreColor(score);
    const isSel = selIdx === site.index;

    const size = isTop ? 28 : 18;
    const icon = L.divIcon({
      className: '',
      iconAnchor: [size/2, size/2],
      html: `<div style="
        width:${size}px;height:${size}px;border-radius:50%;
        background:${col};
        border:${isSel?'3px solid #fff':'2px solid '+col+'88'};
        display:flex;align-items:center;justify-content:center;
        box-shadow:0 0 ${isTop?12:6}px ${col}${isTop?'88':'44'};
        cursor:pointer;
        font-family:'DM Mono',monospace;font-size:9px;font-weight:700;color:#050d18;
      ">${isTop&&rank?rank:''}</div>`
    });

    const m = L.marker([site.lat, site.lon], {icon})
      .bindPopup(`
        <div style="min-width:200px">
          <div style="font-family:'Syne',sans-serif;font-size:14px;font-weight:700;margin-bottom:2px">${site.name}</div>
          <div style="color:#4a7090;font-size:11px;margin-bottom:10px">${site.region.replace(/_/g,' ')} · ${site.lat.toFixed(4)}°N ${site.lon.toFixed(4)}°E</div>
          ${isTop?`<div style="background:${col}22;border:1px solid ${col}44;border-radius:6px;padding:4px 10px;font-size:11px;color:${col};margin-bottom:8px;font-weight:600">Rank #${rank} for ${curSp.replace('_',' ')}</div>`:''}
          <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:5px;font-size:11px;margin-bottom:8px">
            <div><div style="color:#4a7090">Cobia</div><div style="font-family:monospace;color:${scoreColor(site.score_cobia||0)}">${(site.score_cobia||0).toFixed(3)}</div></div>
            <div><div style="color:#4a7090">Catfish</div><div style="font-family:monospace;color:${scoreColor(site.score_striped_catfish||0)}">${(site.score_striped_catfish||0).toFixed(3)}</div></div>
            <div><div style="color:#4a7090">Prawns</div><div style="font-family:monospace;color:${scoreColor(site.score_prawns||0)}">${(site.score_prawns||0).toFixed(3)}</div></div>
          </div>
          <button onclick="selectSite(${site.index})" style="width:100%;background:${col};color:#050d18;border:none;border-radius:8px;padding:7px;font-size:12px;font-weight:600;cursor:pointer;font-family:'DM Sans',sans-serif">
            View Details →
          </button>
        </div>`)
      .addTo(map);

    m.on('click', () => selectSite(site.index));
    markers[site.index] = m;
  });

  // Ranked list
  renderList(sorted.slice(0, topN));

  // Refresh detail panel if open
  if(selIdx !== null){
    const site = allSites.find(s=>s.index===selIdx);
    if(site) renderDetail(site);
  }
}

function renderList(topSites){
  const key = spKey(curSp);
  const el = document.getElementById('site-list');
  el.innerHTML = topSites.map((site, i) => {
    const score = site[key]||0;
    const col   = scoreColor(score);
    const isSel = selIdx === site.index;
    return `<div class="site-item${isSel?' sel':''}" id="si-${site.index}" onclick="selectSite(${site.index})">
      <div class="site-bar" style="background:${col}"></div>
      <div class="site-head">
        <span class="site-rank">#${i+1}</span>
        <span class="site-name">${site.name.replace(/AquaSensor_\d+_/,'')}</span>
        <span class="site-score" style="color:${col}">${score.toFixed(3)}</span>
      </div>
      <div class="site-meta">
        <span>${site.region.replace(/_/g,' ')}</span>
        <span>${site.lat.toFixed(3)}°N ${site.lon.toFixed(3)}°E</span>
      </div>
    </div>`;
  }).join('');
}

function selectSite(idx){
  selIdx = idx;
  const site = allSites.find(s=>s.index===idx);
  if(!site) return;

  // Highlight list item
  document.querySelectorAll('.site-item').forEach(e=>e.classList.remove('sel'));
  document.getElementById('si-'+idx)?.classList.add('sel');

  // Fly to on map
  map.flyTo([site.lat, site.lon], 8, {duration:1});
  if(markers[idx]) markers[idx].openPopup();

  renderDetail(site);
  render(); // refresh marker borders
}

// ── Remediation knowledge base ───────────────────────────────
const REMEDIATION = {
  temperature: {
    optimal: [26, 31],
    check: (v) => v > 31 ? 'high' : v < 26 ? 'low' : 'ok',
    high: {
      label: 'Temperature too high',
      icon: '🌡',
      actions: [
        'Install shade nets or floating covers over cage area',
        'Move cages to deeper water (>10m) where temperature is cooler',
        'Increase water circulation to bring cooler water from depth',
        'Consider seasonal relocation during summer peak months',
      ]
    },
    low: {
      label: 'Temperature too low',
      icon: '❄',
      actions: [
        'Relocate cages to shallower sunlit zones',
        'Wait for seasonal warming — avoid stocking during cold months',
        'Use darker cage netting to retain heat',
      ]
    }
  },
  salinity: {
    optimal: [28, 36],
    check: (v) => v > 36 ? 'high' : v < 28 ? 'low' : 'ok',
    high: {
      label: 'Salinity too high',
      icon: '🧂',
      actions: [
        'Relocate site closer to river delta or freshwater input zones',
        'Monitor during dry season — salinity rises with evaporation',
        'Consider species tolerant of high salinity (e.g. marine prawns)',
      ]
    },
    low: {
      label: 'Salinity too low',
      icon: '💧',
      actions: [
        'Move cages further offshore away from river influence',
        'Avoid monsoon season when freshwater runoff peaks',
        'Switch to euryhaline species like striped catfish',
      ]
    }
  },
  dissolved_oxygen: {
    optimal: [5.5, 9],
    check: (v) => v < 5.5 ? 'low' : 'ok',
    low: {
      label: 'Dissolved oxygen too low',
      icon: '💨',
      actions: [
        'Install surface aerators or paddle wheel aerators near cages',
        'Reduce stocking density to lower biological oxygen demand',
        'Increase water flow through cages using current deflectors',
        'Avoid placing cages in stagnant enclosed bays',
        'Monitor at dawn — DO is lowest just before sunrise',
      ]
    }
  },
  ph: {
    optimal: [7.8, 8.5],
    check: (v) => v < 7.8 ? 'low' : v > 8.5 ? 'high' : 'ok',
    low: {
      label: 'pH too low (acidic)',
      icon: '⚗',
      actions: [
        'Apply agricultural lime (CaCO3) to buffer acidity',
        'Increase water exchange rate to dilute acidic water',
        'Avoid sites near industrial or agricultural discharge zones',
        'Check for organic matter decomposition causing CO2 buildup',
      ]
    },
    high: {
      label: 'pH too high (alkaline)',
      icon: '⚗',
      actions: [
        'Increase water flow to dilute alkalinity',
        'Avoid sites with heavy algal bloom (algae raises pH)',
        'Add CO2 injection if using controlled environments',
      ]
    }
  },
  current_speed: {
    optimal: [0.05, 0.3],
    check: (v) => v > 0.3 ? 'high' : v < 0.05 ? 'low' : 'ok',
    high: {
      label: 'Current too strong',
      icon: '🌊',
      actions: [
        'Use submersible or semi-submersible cage designs',
        'Anchor cages with heavier mooring systems',
        'Relocate to sheltered bay or behind natural breakwater',
        'Install current deflectors upstream of cages',
      ]
    },
    low: {
      label: 'Current too weak (poor flushing)',
      icon: '🏊',
      actions: [
        'Relocate to area with better tidal or wind-driven circulation',
        'Install mechanical water circulators inside cages',
        'Reduce stocking density to prevent waste accumulation',
        'Avoid enclosed lagoons with limited water exchange',
      ]
    }
  }
};

function getRemediationHtml(site, sp) {
  const spOptimal = {
    cobia:           { temp:[26,31], sal:[30,36], do:[5.5,9], ph:[7.8,8.5], curr:[0.05,0.3] },
    striped_catfish: { temp:[25,32], sal:[0,15],  do:[4,9],   ph:[7.5,8.5], curr:[0.02,0.25]},
    prawns:          { temp:[26,33], sal:[15,30], do:[4,9],   ph:[7.8,8.5], curr:[0.02,0.25]},
  };
  const opt = spOptimal[sp] || spOptimal.cobia;

  const issues = [];

  const t = site.temperature || 0;
  if(t > opt.temp[1]) issues.push({ param:'Temperature', val:`${t.toFixed(1)}°C`, target:`${opt.temp[0]}–${opt.temp[1]}°C`, status:'high', ...REMEDIATION.temperature.high });
  else if(t < opt.temp[0]) issues.push({ param:'Temperature', val:`${t.toFixed(1)}°C`, target:`${opt.temp[0]}–${opt.temp[1]}°C`, status:'low', ...REMEDIATION.temperature.low });

  const s = site.salinity || 0;
  if(s > opt.sal[1]) issues.push({ param:'Salinity', val:`${s.toFixed(1)} PSU`, target:`${opt.sal[0]}–${opt.sal[1]} PSU`, status:'high', ...REMEDIATION.salinity.high });
  else if(s < opt.sal[0]) issues.push({ param:'Salinity', val:`${s.toFixed(1)} PSU`, target:`${opt.sal[0]}–${opt.sal[1]} PSU`, status:'low', ...REMEDIATION.salinity.low });

  const d = site.dissolved_oxygen || 0;
  if(d < opt.do[0]) issues.push({ param:'Dissolved O2', val:`${d.toFixed(2)} mg/L`, target:`>${opt.do[0]} mg/L`, status:'low', ...REMEDIATION.dissolved_oxygen.low });

  const p = site.ph || 0;
  if(p < opt.ph[0]) issues.push({ param:'pH', val:`${p.toFixed(2)}`, target:`${opt.ph[0]}–${opt.ph[1]}`, status:'low', ...REMEDIATION.ph.low });
  else if(p > opt.ph[1]) issues.push({ param:'pH', val:`${p.toFixed(2)}`, target:`${opt.ph[0]}–${opt.ph[1]}`, status:'high', ...REMEDIATION.ph.high });

  const c = site.current_speed || 0;
  if(c > opt.curr[1]) issues.push({ param:'Current speed', val:`${c.toFixed(3)} m/s`, target:`${opt.curr[0]}–${opt.curr[1]} m/s`, status:'high', ...REMEDIATION.current_speed.high });
  else if(c < opt.curr[0]) issues.push({ param:'Current speed', val:`${c.toFixed(3)} m/s`, target:`${opt.curr[0]}–${opt.curr[1]} m/s`, status:'low', ...REMEDIATION.current_speed.low });

  if(issues.length === 0) return `
    <div style="background:rgba(0,229,160,.06);border:1px solid rgba(0,229,160,.2);border-radius:8px;padding:12px 14px;margin-bottom:10px">
      <div style="color:#00e5a0;font-weight:600;font-size:13px;margin-bottom:4px">All parameters within optimal range</div>
      <div style="color:#4a7090;font-size:11px">This site is suitable for ${sp.replace('_',' ')} aquaculture. No corrective actions needed.</div>
    </div>`;

  return issues.map(issue => `
    <div style="background:rgba(245,158,11,.06);border:1px solid rgba(245,158,11,.2);border-radius:8px;padding:12px 14px;margin-bottom:8px">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px">
        <div style="color:#f59e0b;font-weight:600;font-size:12px">${issue.icon} ${issue.label}</div>
        <div style="font-family:var(--mono);font-size:10px;color:#ff4d6d">${issue.val}</div>
      </div>
      <div style="font-size:10px;color:#4a7090;margin-bottom:8px">Optimal for ${sp.replace('_',' ')}: ${issue.target}</div>
      <div style="font-size:10px;font-weight:600;color:#e8f4f8;margin-bottom:5px;text-transform:uppercase;letter-spacing:.06em">Corrective actions</div>
      ${issue.actions.map(a => `
        <div style="display:flex;gap:7px;margin-bottom:4px;font-size:11px;color:#b0c4d8">
          <span style="color:#00e5a0;flex-shrink:0">→</span>
          <span>${a}</span>
        </div>`).join('')}
    </div>`).join('');
}

function renderDetail(site){
  const key   = spKey(curSp);
  const score = site[key] || 0;
  const col   = scoreColor(score);
  const grade = gradeLabel(score);
  const best  = site.best_species || '—';
  const bestScore = site.best_score || 0;

  document.getElementById('rpanel-empty').style.display = 'none';
  const pc = document.getElementById('rpanel-content');
  pc.style.display = 'flex';
  pc.innerHTML = `
    <div class="rph">
      <div>
        <div class="rpt">${site.name.replace(/AquaSensor_\d+_/,'Sensor ')}</div>
        <div class="rps">${site.region.replace(/_/g,' ')} · ${site.lat.toFixed(4)}°N, ${site.lon.toFixed(4)}°E</div>
      </div>
      <button class="xbtn" onclick="closeDetail()">✕</button>
    </div>

    <div class="tabs" id="dtabs" style="display:flex;border-bottom:1px solid var(--border);flex-shrink:0">
      <div class="tab active" onclick="switchDTab('overview',this)" style="flex:1;padding:9px 4px;text-align:center;font-size:11px;font-weight:500;cursor:pointer;border-bottom:2px solid var(--accent);color:var(--accent)">Overview</div>
      <div class="tab" onclick="switchDTab('remediation',this)" style="flex:1;padding:9px 4px;text-align:center;font-size:11px;font-weight:500;cursor:pointer;border-bottom:2px solid transparent;color:var(--muted)">Remediation</div>
    </div>

    <div class="rpanel-body" id="dtab-body">
      ${getOverviewHtml(site, col, score, grade, best, bestScore)}
    </div>`;

  window._curDetailSite = site;
}

function switchDTab(tab, el){
  document.querySelectorAll('#dtabs .tab').forEach(t=>{
    t.style.borderBottomColor='transparent';
    t.style.color='var(--muted)';
  });
  el.style.borderBottomColor='var(--accent)';
  el.style.color='var(--accent)';
  const site = window._curDetailSite;
  if(!site) return;
  const key = spKey(curSp);
  const score = site[key]||0;
  const col = scoreColor(score);
  const grade = gradeLabel(score);
  document.getElementById('dtab-body').innerHTML =
    tab === 'overview'
      ? getOverviewHtml(site, col, score, grade, site.best_species||'—', site.best_score||0)
      : getRemediationHtml(site, curSp);
}

function getOverviewHtml(site, col, score, grade, best, bestScore){
  return `
    <div class="score-bar-wrap">
      <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:4px">
        <span style="color:var(--muted)">${curSp.replace('_',' ')} suitability</span>
        <span style="font-family:var(--mono);color:${col}">${score.toFixed(4)}</span>
      </div>
      <div class="score-bar-bg"><div class="score-bar-fill" style="width:${(score*100).toFixed(1)}%;background:${col}"></div></div>
      <div style="font-size:10px;color:${col};margin-top:3px;font-weight:600">${grade}</div>
    </div>

    <div class="slabel" style="margin-bottom:8px">All species scores</div>
    <div class="sp-scores">
      <div class="sp-card">
        <div class="sp-name">Cobia</div>
        <div class="sp-val" style="color:${scoreColor(site.score_cobia||0)}">${(site.score_cobia||0).toFixed(3)}</div>
      </div>
      <div class="sp-card">
        <div class="sp-name">Catfish</div>
        <div class="sp-val" style="color:${scoreColor(site.score_striped_catfish||0)}">${(site.score_striped_catfish||0).toFixed(3)}</div>
      </div>
      <div class="sp-card">
        <div class="sp-name">Prawns</div>
        <div class="sp-val" style="color:${scoreColor(site.score_prawns||0)}">${(site.score_prawns||0).toFixed(3)}</div>
      </div>
    </div>

    <div class="prow" style="margin-top:4px">
      <span class="pname">Best species</span>
      <span class="pval" style="color:var(--accent)">${best}</span>
    </div>
    <div class="prow">
      <span class="pname">Best score</span>
      <span class="pval" style="color:var(--accent)">${typeof bestScore==='number'?bestScore.toFixed(4):bestScore}</span>
    </div>

    <div class="slabel" style="margin:14px 0 8px">Water parameters</div>
    <div class="prow"><span class="pname">Temperature</span><span class="pval" style="color:${(site.temperature||0)>32?'#f59e0b':'var(--text)'}">${(site.temperature||0).toFixed(2)} °C</span></div>
    <div class="prow"><span class="pname">Salinity</span><span class="pval">${(site.salinity||0).toFixed(2)} PSU</span></div>
    <div class="prow"><span class="pname">Dissolved O2</span><span class="pval" style="color:${(site.dissolved_oxygen||0)<4.5?'#ff4d6d':(site.dissolved_oxygen||0)<5.5?'#f59e0b':'var(--text)'}">${(site.dissolved_oxygen||0).toFixed(2)} mg/L</span></div>
    <div class="prow"><span class="pname">pH</span><span class="pval">${(site.ph||0).toFixed(3)}</span></div>
    <div class="prow"><span class="pname">Current speed</span><span class="pval">${(site.current_speed||0).toFixed(3)} m/s</span></div>
    <div class="prow"><span class="pname">Data quality</span><span class="pval">${(((site.data_quality||1)*100)).toFixed(1)}%</span></div>

    <div class="slabel" style="margin:14px 0 8px">Location</div>
    <div class="prow"><span class="pname">Latitude</span><span class="pval">${site.lat.toFixed(4)}° N</span></div>
    <div class="prow"><span class="pname">Longitude</span><span class="pval">${site.lon.toFixed(4)}° E</span></div>
    <div class="prow"><span class="pname">Region</span><span class="pval">${site.region.replace(/_/g,' ')}</span></div>`;
}

function closeDetail(){
  selIdx = null;
  document.getElementById('rpanel-empty').style.display='flex';
  document.getElementById('rpanel-content').style.display='none';
  document.querySelectorAll('.site-item').forEach(e=>e.classList.remove('sel'));
  render();
}

// Initial load + auto-refresh every 15s
fetchData();
setInterval(fetchData, 15000);
</script></body></html>"""


if __name__ == "__main__":
    log.info(f"AquaSense v3 → http://localhost:{PORT}")
    app.run(host="0.0.0.0", port=PORT, debug=False)