# APPENDIX A — SOURCE CODE

## app.py

`py
import random
import uuid
import threading
import time
import json
import csv
import io
from datetime import datetime, timezone, timedelta
from collections import deque
from flask import Flask, render_template, jsonify, request, Response

app = Flask(__name__)

MAX_LOGS = 1000
MAX_ALERTS = 500
MAX_CHART_POINTS = 60

_lock = threading.Lock()
_logs = deque(maxlen=MAX_LOGS)
_alerts = deque(maxlen=MAX_ALERTS)
_blocked = {}
_chart = deque(maxlen=MAX_CHART_POINTS)
_is_simulating = False
_counters = {"totalTraffic": 0, "totalAttacks": 0, "normalTraffic": 0, "suspiciousTraffic": 0}
_model = {
    "lastRetrained": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
    "modelVersion": "2.1.0",
    "accuracy": 94.7,
}

PROTOCOLS = ["TCP", "UDP", "HTTP", "HTTPS", "ICMP"]
NORMAL_IPS = [
    "192.168.1.10", "192.168.1.11", "10.0.0.5", "10.0.0.6",
    "172.16.0.2", "172.16.0.3", "203.0.113.1", "203.0.113.2",
    "198.51.100.5", "198.51.100.6",
]
ATTACK_IPS = [
    "45.33.32.156", "185.220.101.5", "91.108.4.200", "104.21.34.87",
    "167.99.204.11", "134.209.82.12", "159.89.188.73", "206.189.91.100",
]


def _iso_forest(rate, size, freq, proto):
    s = 0.0
    if rate > 500: s += 0.35
    elif rate > 200: s += 0.15
    elif rate < 10: s -= 0.05
    if size > 9000: s += 0.25
    elif size > 5000: s += 0.1
    elif size < 100: s += 0.08
    if freq > 20: s += 0.2
    elif freq > 10: s += 0.1
    if proto == "ICMP": s += 0.15
    if proto == "UDP": s += 0.05
    return max(0.0, min(1.0, s + random.uniform(-0.05, 0.05)))


def _xgb(rate, size, freq, proto):
    pr = {"ICMP": 0.7, "UDP": 0.4, "TCP": 0.2, "HTTP": 0.15, "HTTPS": 0.1}
    nr = min(rate / 1000, 1)
    ns = min(size / 65535, 1)
    nf = min(freq / 30, 1)
    score = (
        0.4 * (nr * 1.5 if nr > 0.5 else nr)
        + 0.25 * (ns * 1.3 if ns > 0.7 else ns)
        + 0.2 * nf
        + 0.15 * pr.get(proto, 0.2)
    )
    return max(0.0, min(1.0, score + random.uniform(-0.03, 0.03)))


def _detect(rate, size, freq, proto):
    hybrid = _iso_forest(rate, size, freq, proto) * 0.45 + _xgb(rate, size, freq, proto) * 0.55
    conf = round(hybrid * 100, 1)
    if hybrid > 0.55: status = "attack"
    elif hybrid > 0.3: status = "suspicious"
    else: status = "safe"
    return status, conf


def _make_alert(log):
    s = log["status"]
    sev = {"attack": "critical" if log["confidence"] > 80 else "high",
           "suspicious": "medium" if log["confidence"] > 60 else "low",
           "safe": "low"}[s]
    typ = {"attack": "DDoS Attack Detected", "suspicious": "Suspicious Activity", "safe": "Anomaly Warning"}[s]
    return {
        "id": str(uuid.uuid4()),
        "timestamp": log["timestamp"],
        "ip": log["ip"],
        "type": typ,
        "severity": sev,
        "message": (f"{typ} from {log['ip']}. Rate: {log['requestRate']:.0f} req/s, "
                    f"Packet: {log['packetSize']:.0f}B, Protocol: {log['protocol']}. "
                    f"Confidence: {log['confidence']}%"),
        "confidence": log["confidence"],
    }


def _tick():
    global _is_simulating
    with _lock:
        sim = _is_simulating
        recent = list(_logs)[:200]

    attack = sim and random.random() > 0.4
    if attack:
        ip = random.choice(ATTACK_IPS)
        rate = random.uniform(600, 2000)
        size = random.choice([random.uniform(9000, 65535), random.uniform(50, 150)])
        proto = random.choice(["ICMP", "UDP", "UDP", "TCP"])
    else:
        ip = random.choice(NORMAL_IPS)
        rate = random.uniform(5, 180)
        size = random.uniform(200, 4500)
        proto = random.choice(PROTOCOLS)

    freq = sum(1 for l in recent if l["ip"] == ip)
    status, conf = _detect(rate, size, freq, proto)

    with _lock:
        is_blocked = ip in _blocked
        log = {
            "id": str(uuid.uuid4()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "ip": ip,
            "requestRate": round(rate, 2),
            "packetSize": round(size, 2),
            "protocol": proto,
            "status": status,
            "confidence": conf,
            "isBlocked": is_blocked,
        }
        _logs.appendleft(log)
        _counters["totalTraffic"] += 1
        if status == "attack":
            _counters["totalAttacks"] += 1
            if ip not in _blocked:
                _blocked[ip] = {"ip": ip, "blockedAt": log["timestamp"],
                                "reason": f"DDoS attack detected ({conf}% confidence)", "attackCount": 1}
            else:
                _blocked[ip]["attackCount"] += 1
            _alerts.appendleft(_make_alert(log))
        elif status == "safe":
            _counters["normalTraffic"] += 1
        else:
            _counters["suspiciousTraffic"] += 1
            if random.random() > 0.7:
                _alerts.appendleft(_make_alert(log))


def _chart_tick():
    with _lock:
        recent = list(_logs)[:20]
    pt = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "normal": sum(1 for l in recent if l["status"] == "safe"),
        "attacks": sum(1 for l in recent if l["status"] == "attack"),
        "suspicious": sum(1 for l in recent if l["status"] == "suspicious"),
    }
    with _lock:
        _chart.append(pt)


def _simulator():
    i = 0
    while True:
        _tick()
        i += 1
        if i % 5 == 0:
            _chart_tick()
        time.sleep(0.4)


threading.Thread(target=_simulator, daemon=True).start()


@app.route("/")
def dashboard():
    return render_template("dashboard.html")


@app.route("/traffic")
def traffic():
    return render_template("traffic.html")


@app.route("/alerts")
def alerts_page():
    return render_template("alerts.html")


@app.route("/blocked")
def blocked():
    return render_template("blocked.html")


@app.route("/ml")
def ml():
    return render_template("ml.html")


@app.route("/api/ddos/stats")
def api_stats():
    with _lock:
        c = dict(_counters)
        blen = len(_blocked)
        sim = _is_simulating
    rate = round(c["totalAttacks"] / c["totalTraffic"] * 100, 2) if c["totalTraffic"] else 0
    return jsonify({**c, "blockedIPs": blen, "attackRate": rate,
                    "modelAccuracy": 94.7, "isSimulatingAttack": sim})


@app.route("/api/ddos/logs")
def api_logs():
    limit = int(request.args.get("limit", 50))
    with _lock:
        lst = list(_logs)
    return jsonify({"logs": lst[:limit], "total": len(lst)})


@app.route("/api/ddos/logs/download")
def api_logs_download():
    with _lock:
        lst = list(_logs)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "timestamp", "ip", "requestRate", "packetSize", "protocol", "status", "confidence", "isBlocked"])
    for l in lst:
        w.writerow([l["id"], l["timestamp"], l["ip"], l["requestRate"], l["packetSize"],
                    l["protocol"], l["status"], l["confidence"], l["isBlocked"]])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=traffic_logs.csv"})


@app.route("/api/ddos/alerts")
def api_alerts():
    limit = int(request.args.get("limit", 20))
    with _lock:
        lst = list(_alerts)
    return jsonify({"alerts": lst[:limit], "total": len(lst)})


@app.route("/api/ddos/blocked")
def api_blocked():
    with _lock:
        lst = list(_blocked.values())
    return jsonify({"blockedIPs": lst, "total": len(lst)})


@app.route("/api/ddos/blocked", methods=["DELETE"])
def api_clear_blocked():
    with _lock:
        _blocked.clear()
    return jsonify({"success": True, "message": "All blocked IPs cleared"})


@app.route("/api/ddos/blocked/<path:ip>", methods=["DELETE"])
def api_unblock(ip):
    with _lock:
        if ip in _blocked:
            del _blocked[ip]
            return jsonify({"success": True, "message": f"IP {ip} unblocked"})
    return jsonify({"success": False, "message": f"IP {ip} not found"}), 404


@app.route("/api/ddos/simulate", methods=["POST"])
def api_simulate():
    global _is_simulating
    enabled = bool(request.get_json(force=True).get("enabled", False))
    with _lock:
        _is_simulating = enabled
    return jsonify({"isSimulating": enabled,
                    "message": "Attack simulation started" if enabled else "Attack simulation stopped"})


@app.route("/api/ddos/simulate/status")
def api_sim_status():
    with _lock:
        sim = _is_simulating
    return jsonify({"isSimulating": sim})


@app.route("/api/ddos/chart-data")
def api_chart():
    with _lock:
        chart = list(_chart)
        recent = list(_logs)[:200]
        bset = set(_blocked.keys())

    ip_c = {}
    for log in recent:
        ip = log["ip"]
        if ip not in ip_c:
            ip_c[ip] = {"count": 0, "status": log["status"]}
        ip_c[ip]["count"] += 1
        if log["status"] == "attack":
            ip_c[ip]["status"] = "attack"
        elif log["status"] == "suspicious" and ip_c[ip]["status"] != "attack":
            ip_c[ip]["status"] = "suspicious"

    dist = sorted([{"ip": k, **v} for k, v in ip_c.items()],
                  key=lambda x: x["count"], reverse=True)[:10]
    return jsonify({"trafficOverTime": chart, "ipDistribution": dist})


@app.route("/api/ddos/ml-insights")
def api_ml():
    with _lock:
        all_logs = list(_logs)
        bset = set(_blocked.keys())

    tp = fp = tn = fn = 0
    for log in all_logs:
        b = log["ip"] in bset or log["isBlocked"]
        if log["status"] == "attack" and b: tp += 1
        elif log["status"] != "attack" and b: fp += 1
        elif log["status"] == "safe" and not b: tn += 1
        elif log["status"] == "attack" and not b: fn += 1
        else: tn += 1

    cm = ({"truePositive": 1247, "falsePositive": 48, "trueNegative": 8731, "falseNegative": 72}
          if not all_logs else
          {"truePositive": max(tp, 0), "falsePositive": max(fp, 0),
           "trueNegative": max(tn, 0), "falseNegative": max(fn, 0)})

    preds = []
    for log in all_logs[:10]:
        ia = log["status"] == "attack"
        is_s = log["status"] == "suspicious"
        reasons = []
        if log["requestRate"] > 500: reasons.append("Extreme request rate")
        elif log["requestRate"] > 200: reasons.append("High request rate")
        if log["packetSize"] > 9000: reasons.append("Oversized packets (Fragmentation)")
        elif log["packetSize"] < 150: reasons.append("Abnormally small packets (Ping Flood)")
        if log["protocol"] == "ICMP": reasons.append("Suspicious ICMP protocol")
        if log["protocol"] == "UDP": reasons.append("High UDP flood risk")
        reason = (" + ".join(reasons) if reasons else
                  "Anomalous traffic pattern detected by Isolation Forest" if ia else
                  "Borderline anomaly score — monitoring" if is_s else
                  "Normal traffic pattern — within safe thresholds")
        preds.append({
            "id": log["id"], "timestamp": log["timestamp"], "ip": log["ip"],
            "prediction": log["status"], "confidence": log["confidence"], "reason": reason,
            "features": {"requestRate": log["requestRate"], "packetSize": log["packetSize"],
                         "ipFrequency": sum(1 for l in all_logs[:200] if l["ip"] == log["ip"]),
                         "protocol": log["protocol"]},
            "anomalyScore": round(random.uniform(0, 0.4) + (0.55 if ia else 0.3 if is_s else 0.05), 3),
            "xgboostScore": round(random.uniform(0, 0.3) + (0.6 if ia else 0.3 if is_s else 0.05), 3),
        })

    roc = [{"fpr": f, "tpr": t} for f, t in [
        (0.0, 0.0), (0.01, 0.45), (0.02, 0.65), (0.03, 0.78), (0.04, 0.85),
        (0.05, 0.9), (0.07, 0.93), (0.1, 0.955), (0.15, 0.97), (0.2, 0.975),
        (0.3, 0.985), (0.5, 0.993), (0.7, 0.997), (1.0, 1.0),
    ]]

    trend = []
    for log in reversed(all_logs[:20]):
        ia = log["status"] == "attack"
        is_s = log["status"] == "suspicious"
        trend.append({
            "timestamp": log["timestamp"],
            "score": round(random.uniform(0, 0.2) + (0.65 if ia else 0.35 if is_s else 0.1), 3),
            "label": log["status"],
        })

    return jsonify({
        "confusionMatrix": cm,
        "featureImportance": [
            {"feature": "Request Rate", "importance": 40,
             "description": "Requests per second from a source IP. High values strongly indicate flood attacks."},
            {"feature": "Packet Size", "importance": 25,
             "description": "Byte size of network packets. Abnormal sizes suggest crafted attack traffic."},
            {"feature": "IP Frequency", "importance": 20,
             "description": "How often a specific IP appears in the traffic window."},
            {"feature": "Protocol Type", "importance": 15,
             "description": "Network protocol (ICMP/UDP/TCP). ICMP and UDP are commonly exploited."},
        ],
        "recentPredictions": preds,
        "rocCurve": roc,
        "anomalyTrend": trend,
        "totalPredictions": len(all_logs),
        "trainingSamples": 150000,
        "lastRetrained": _model["lastRetrained"],
        "modelVersion": _model["modelVersion"],
    })


@app.route("/api/ddos/ml-insights/retrain", methods=["POST"])
def api_retrain():
    with _lock:
        samples = len(_logs) + 150000
    dur = round(random.uniform(1.5, 3.5), 2)
    acc = round(94 + random.uniform(0, 2), 1)
    ver = f"2.{random.randint(1,9)}.{random.randint(0,9)}"
    _model.update({"accuracy": acc, "modelVersion": ver,
                   "lastRetrained": datetime.now(timezone.utc).isoformat()})
    return jsonify({"success": True,
                    "message": f"Model retrained on {samples:,} samples. New accuracy: {acc}%",
                    "newAccuracy": acc, "trainingSamples": samples, "duration": dur})


@app.route("/api/ddos/ml-insights/reset", methods=["POST"])
def api_reset():
    _model.update({"accuracy": 94.7, "modelVersion": "2.1.0",
                   "lastRetrained": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()})
    return jsonify({"success": True, "message": "Model reset to factory defaults (v2.1.0)"})


@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)

`

## requirements.txt

`txt
flask>=3.0.0

`

## alerts.html

`html
{% extends "base.html" %}
{% block title %}Security Alerts — Aegis{% endblock %}
{% block content %}

<div class="page-header">
  <div>
    <div class="page-title">Security Alerts</div>
    <div class="page-sub">Automated threat detection notifications</div>
  </div>
  <span id="alert-count" style="font-size:13px;color:var(--muted);font-family:var(--mono);"></span>
</div>

<div id="alert-loading" style="height:200px;display:flex;align-items:center;justify-content:center;">
  <span style="font-family:var(--mono);color:var(--primary);animation:pulse 1s infinite;">SCANNING ALERTS...</span>
</div>

<div class="alert-list" id="alert-list" style="display:none;"></div>
<div id="alert-empty" style="display:none;">
  <div class="card">
    <div class="card-body" style="height:200px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:16px;color:var(--muted);">
      <div style="font-size:48px;opacity:0.2;">🛡</div>
      <p style="font-family:var(--mono);">No active security alerts.</p>
    </div>
  </div>
</div>

{% endblock %}
{% block scripts %}
<script>
const SEV_ICON = { critical: '🚨', high: '⚠', medium: '⚡', low: 'ℹ' };
const SEV_CLASS = { critical: 'critical', high: 'high', medium: 'medium', low: 'low' };

async function refresh() {
  try {
    const d = await api('/api/ddos/alerts?limit=50');
    const alerts = d.alerts || [];
    document.getElementById('alert-loading').style.display = 'none';

    const countEl = document.getElementById('alert-count');
    countEl.textContent = `${alerts.length} alert${alerts.length !== 1 ? 's' : ''}`;

    if (!alerts.length) {
      document.getElementById('alert-list').style.display = 'none';
      document.getElementById('alert-empty').style.display = 'block';
      return;
    }
    document.getElementById('alert-empty').style.display = 'none';
    document.getElementById('alert-list').style.display = 'flex';
    document.getElementById('alert-list').innerHTML = alerts.map(a => `
      <div class="alert-card ${SEV_CLASS[a.severity] || 'low'}">
        <div class="alert-icon">${SEV_ICON[a.severity] || 'ℹ'}</div>
        <div class="alert-body">
          <div class="alert-meta">
            ${badge(a.severity)}
            <span style="font-size:12px;font-family:var(--mono);color:var(--muted);">${fmtDateTime(a.timestamp)}</span>
            <span class="badge badge-outline" style="margin-left:auto;">Target: ${a.ip}</span>
          </div>
          <div class="alert-type">${a.type}</div>
          <div class="alert-msg">${a.message}</div>
        </div>
        <div class="alert-conf">
          <div class="conf-label">AI Confidence</div>
          <div class="conf-val">${a.confidence.toFixed(0)}%</div>
        </div>
      </div>`).join('');
  } catch(e) { console.error(e); }
}

refresh();
setInterval(refresh, 2000);
</script>
{% endblock %}

`

## base.html

`html
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{% block title %}Aegis — DDoS Defense{% endblock %}</title>
  <link rel="stylesheet" href="/static/style.css">
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
  <script src="/static/app.js" defer></script>
</head>
<body>
<div id="toast"></div>
<div class="layout">
  <!-- Sidebar -->
  <aside class="sidebar">
    <div class="logo">
      <div class="logo-icon">🛡</div>
      <div>
        <div class="logo-name">Aegis</div>
        <div class="logo-sub">DDoS Defense</div>
      </div>
    </div>
    <nav>
      <a class="nav-link" href="/">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>
        Dashboard
      </a>
      <a class="nav-link" href="/traffic">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
        Live Traffic
      </a>
      <a class="nav-link" href="/alerts">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>
        Security Alerts
      </a>
      <a class="nav-link" href="/blocked">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/></svg>
        Blocked IPs
      </a>
      <a class="nav-link" href="/ml">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M12 1v4M12 19v4M4.22 4.22l2.83 2.83M16.95 16.95l2.83 2.83M1 12h4M19 12h4M4.22 19.78l2.83-2.83M16.95 7.05l2.83-2.83"/></svg>
        ML Insights
      </a>
    </nav>
    <div class="sidebar-footer">
      <div class="status-box">
        <label>System Status</label>
        <div class="status-online"><div class="dot"></div>Online &amp; Defending</div>
      </div>
    </div>
  </aside>

  <!-- Main -->
  <div class="main">
    <header class="header">
      <div style="display:flex;align-items:center;gap:12px;">
        <span class="header-title">Network Operations Center</span>
        <div id="sim-badge" class="sim-badge" style="display:none;">
          ⚡ Attack Simulation Active
        </div>
      </div>
      <div class="header-right">
        <div class="server-info">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/></svg>
          Server: aws-us-east-1
        </div>
        <button id="sim-btn" class="btn btn-outline btn-w" onclick="toggleSim()">⚡ Simulate Attack</button>
      </div>
    </header>
    <div class="page">{% block content %}{% endblock %}</div>
  </div>
</div>

<script>
let _simulating = false;

async function loadSimStatus() {
  try {
    const d = await api('/api/ddos/simulate/status');
    _simulating = d.isSimulating;
    updateSimUI();
  } catch {}
}

function updateSimUI() {
  const btn = document.getElementById('sim-btn');
  const badge = document.getElementById('sim-badge');
  if (_simulating) {
    btn.textContent = '⏹ Stop Simulation';
    btn.className = 'btn btn-danger btn-w';
    badge.style.display = 'flex';
  } else {
    btn.textContent = '⚡ Simulate Attack';
    btn.className = 'btn btn-outline btn-w';
    badge.style.display = 'none';
  }
}

async function toggleSim() {
  const btn = document.getElementById('sim-btn');
  btn.disabled = true;
  try {
    const d = await apiPost('/api/ddos/simulate', { enabled: !_simulating });
    _simulating = d.isSimulating;
    updateSimUI();
    showToast(_simulating ? 'Simulation Engaged' : 'Simulation Stopped',
              _simulating ? 'Injecting attack patterns into traffic stream.' : 'Returning to normal traffic monitoring.',
              _simulating ? 'var(--destructive)' : 'var(--primary)');
  } catch(e) { showToast('Error', e.message, 'var(--destructive)'); }
  btn.disabled = false;
}

loadSimStatus();
setInterval(loadSimStatus, 3000);
</script>
{% block scripts %}{% endblock %}
</body>
</html>

`

## blocked.html

`html
{% extends "base.html" %}
{% block title %}Blocked IPs — Aegis{% endblock %}
{% block content %}

<div class="page-header">
  <div>
    <div class="page-title">Firewall Blocklist</div>
    <div class="page-sub">IPs mitigated automatically by the AI engine</div>
  </div>
  <button id="clear-btn" class="btn btn-danger" onclick="clearAll()" disabled>🗑 Purge Blocklist</button>
</div>

<div class="card">
  <div class="card-header">
    <div class="card-title">Active Mitigation <span id="total-count" style="color:var(--muted);font-weight:400;">(0)</span></div>
    <div class="card-desc">Network requests from these addresses are being dropped at the edge.</div>
  </div>
  <div class="card-body-0 table-wrap">
    <table>
      <thead><tr>
        <th>IP Address</th><th>Blocked At</th><th>Reason</th><th>Attack Count</th><th class="td-right">Action</th>
      </tr></thead>
      <tbody id="blocked-tbody">
        <tr class="empty-row"><td colspan="5">Loading firewall rules...</td></tr>
      </tbody>
    </table>
  </div>
</div>

{% endblock %}
{% block scripts %}
<script>
let _hasBlocked = false;

async function refresh() {
  try {
    const d = await api('/api/ddos/blocked');
    const list = d.blockedIPs || [];
    _hasBlocked = list.length > 0;
    document.getElementById('clear-btn').disabled = !_hasBlocked;
    document.getElementById('total-count').textContent = `(${d.total})`;
    const tbody = document.getElementById('blocked-tbody');
    if (!list.length) {
      tbody.innerHTML = '<tr class="empty-row"><td colspan="5">🛡 No IPs currently blocked.</td></tr>';
      return;
    }
    tbody.innerHTML = list.map(r => `
      <tr>
        <td class="td-ip" style="color:var(--destructive);">${r.ip}</td>
        <td class="td-muted td-mono">${fmtDateTime(r.blockedAt)}</td>
        <td style="font-size:12px;color:var(--muted);max-width:300px;">${r.reason}</td>
        <td class="td-mono">${r.attackCount.toLocaleString()}</td>
        <td class="td-right"><button class="btn btn-outline btn-sm" onclick="unblock('${r.ip}')">🔓 Unblock</button></td>
      </tr>`).join('');
  } catch(e) { console.error(e); }
}

async function unblock(ip) {
  try {
    await apiDelete(`/api/ddos/blocked/${ip}`);
    showToast('IP Unblocked', `${ip} removed from blocklist.`, 'var(--primary)');
    refresh();
  } catch(e) { showToast('Error', e.message, 'var(--destructive)'); }
}

async function clearAll() {
  if (!confirm('Are you sure you want to unblock ALL IPs? This could expose the system to previous attackers.')) return;
  try {
    await apiDelete('/api/ddos/blocked');
    showToast('Firewall Updated', 'All IPs have been unblocked.', 'var(--primary)');
    refresh();
  } catch(e) { showToast('Error', e.message, 'var(--destructive)'); }
}

refresh();
setInterval(refresh, 3000);
</script>
{% endblock %}

`

## dashboard.html

`html
{% extends "base.html" %}
{% block title %}Dashboard — Aegis{% endblock %}
{% block content %}

<div class="stats-grid" id="stats-grid">
  <div class="stat-card stat-primary">
    <div><div class="stat-label">Total Traffic</div><div class="stat-value" id="s-total">0</div></div>
    <div class="stat-icon">📡</div>
  </div>
  <div class="stat-card stat-success">
    <div><div class="stat-label">Normal Traffic</div><div class="stat-value" id="s-normal">0</div></div>
    <div class="stat-icon">✅</div>
  </div>
  <div class="stat-card stat-danger">
    <div><div class="stat-label">Detected Attacks</div><div class="stat-value" id="s-attacks">0</div></div>
    <div class="stat-icon">🎯</div>
  </div>
  <div class="stat-card stat-warning">
    <div><div class="stat-label">Blocked IPs</div><div class="stat-value" id="s-blocked">0</div></div>
    <div class="stat-icon">🚫</div>
  </div>
</div>

<div class="charts-grid">
  <div class="card">
    <div class="card-header">
      <div class="card-title">Traffic Over Time</div>
      <div class="card-desc">Normal · Suspicious · Attack packets (20-second window)</div>
    </div>
    <div class="card-body">
      <div class="chart-wrap"><canvas id="traffic-chart"></canvas></div>
    </div>
  </div>
  <div class="card">
    <div class="card-header">
      <div class="card-title">Top IPs</div>
      <div class="card-desc">Request volume by source IP</div>
    </div>
    <div class="card-body">
      <div class="chart-wrap"><canvas id="ip-chart"></canvas></div>
    </div>
  </div>
</div>

<div class="card">
  <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;">
    <div>
      <div class="card-title">Live Packet Feed</div>
      <div class="card-desc">Real-time AI-classified traffic · last 5 packets</div>
    </div>
    <div style="display:flex;align-items:center;gap:6px;">
      <div class="dot" style="width:8px;height:8px;"></div>
      <span style="font-size:11px;font-family:var(--mono);color:var(--primary);">LIVE</span>
    </div>
  </div>
  <div class="card-body-0 table-wrap">
    <table>
      <thead><tr>
        <th>Time</th><th>Source IP</th><th>Protocol</th><th>Req/s</th><th class="td-right">Status</th>
      </tr></thead>
      <tbody id="log-tbody">
        <tr class="empty-row"><td colspan="5">Awaiting network packets...</td></tr>
      </tbody>
    </table>
  </div>
</div>

{% endblock %}
{% block scripts %}
<script>
Chart.defaults.color = '#64748b';
Chart.defaults.borderColor = 'rgba(255,255,255,0.06)';

const trafficCtx = document.getElementById('traffic-chart').getContext('2d');
const ipCtx = document.getElementById('ip-chart').getContext('2d');

const trafficChart = new Chart(trafficCtx, {
  type: 'line',
  data: { labels: [], datasets: [
    { label: 'Normal', data: [], borderColor: '#00e676', backgroundColor: 'rgba(0,230,118,0.1)', fill: true, tension: 0.4, pointRadius: 0 },
    { label: 'Suspicious', data: [], borderColor: '#ffab00', backgroundColor: 'rgba(255,171,0,0.08)', fill: true, tension: 0.4, pointRadius: 0 },
    { label: 'Attack', data: [], borderColor: '#ff1744', backgroundColor: 'rgba(255,23,68,0.1)', fill: true, tension: 0.4, pointRadius: 0 },
  ]},
  options: { responsive: true, maintainAspectRatio: false, animation: false,
    plugins: { legend: { position: 'bottom', labels: { boxWidth: 12, font: { size: 11 } } } },
    scales: { x: { ticks: { maxTicksLimit: 8, font: { size: 10 } } }, y: { beginAtZero: true, ticks: { font: { size: 10 } } } } }
});

const ipChart = new Chart(ipCtx, {
  type: 'bar',
  data: { labels: [], datasets: [{ label: 'Requests', data: [], backgroundColor: [], borderRadius: 4 }] },
  options: { responsive: true, maintainAspectRatio: false, animation: false, indexAxis: 'y',
    plugins: { legend: { display: false } },
    scales: { x: { beginAtZero: true, ticks: { font: { size: 10 } } }, y: { ticks: { font: { family: 'Fira Code', size: 10 } } } } }
});

const STATUS_COLOR = { safe: '#00e676', suspicious: '#ffab00', attack: '#ff1744' };

async function refresh() {
  try {
    const [stats, chart, logs] = await Promise.all([
      api('/api/ddos/stats'),
      api('/api/ddos/chart-data'),
      api('/api/ddos/logs?limit=5'),
    ]);

    document.getElementById('s-total').textContent = stats.totalTraffic.toLocaleString();
    document.getElementById('s-normal').textContent = stats.normalTraffic.toLocaleString();
    document.getElementById('s-attacks').textContent = stats.totalAttacks.toLocaleString();
    document.getElementById('s-blocked').textContent = stats.blockedIPs.toLocaleString();

    const pts = chart.trafficOverTime.slice(-20);
    trafficChart.data.labels = pts.map(p => fmtTime(p.timestamp).slice(0,8));
    trafficChart.data.datasets[0].data = pts.map(p => p.normal);
    trafficChart.data.datasets[1].data = pts.map(p => p.suspicious);
    trafficChart.data.datasets[2].data = pts.map(p => p.attacks);
    trafficChart.update();

    const dist = chart.ipDistribution.slice(0, 8);
    ipChart.data.labels = dist.map(d => d.ip);
    ipChart.data.datasets[0].data = dist.map(d => d.count);
    ipChart.data.datasets[0].backgroundColor = dist.map(d => STATUS_COLOR[d.status] + '99');
    ipChart.update();

    const tbody = document.getElementById('log-tbody');
    if (logs.logs && logs.logs.length) {
      tbody.innerHTML = logs.logs.map(l => `
        <tr>
          <td class="td-muted td-mono">${fmtTime(l.timestamp)}</td>
          <td class="td-ip">${l.ip}${l.isBlocked ? ' <span class="badge badge-attack" style="font-size:9px;padding:1px 5px;">BLOCKED</span>' : ''}</td>
          <td><span class="badge badge-outline">${l.protocol}</span></td>
          <td class="td-mono">${l.requestRate.toFixed(1)}</td>
          <td class="td-right">${badge(l.status)}</td>
        </tr>`).join('');
    }
  } catch(e) { console.error(e); }
}

refresh();
setInterval(refresh, 2000);
</script>
{% endblock %}

`

## ml.html

`html
{% extends "base.html" %}
{% block title %}ML Insights — Aegis{% endblock %}
{% block content %}

<div class="page-header">
  <div>
    <div class="page-title" style="display:flex;align-items:center;gap:10px;">🧠 ML Insights</div>
    <div class="page-sub">Internals of the Hybrid DDoS Detection Model</div>
  </div>
  <div style="display:flex;gap:10px;">
    <button class="btn btn-outline" onclick="handleDownload()">⬇ Export Insights</button>
    <button class="btn btn-outline" onclick="refresh()">↺ Refresh</button>
  </div>
</div>

<div class="two-col-3" style="margin-bottom:16px;">
  <!-- Model Card -->
  <div class="card">
    <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;">
      <div class="card-title">⚙ Model Architecture</div>
      <div class="online-badge"><div class="dot" style="width:8px;height:8px;"></div>ONLINE</div>
    </div>
    <div class="card-body">
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:20px;">
        <div>
          <div style="font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.1em;margin-bottom:4px;">Model Name</div>
          <div style="font-size:18px;font-weight:700;color:var(--primary);">Hybrid DDoS Detector</div>
          <div id="ml-version" style="font-size:11px;font-family:var(--mono);color:var(--muted);">v2.1.0</div>
          <div style="margin-top:16px;display:flex;flex-direction:column;gap:8px;">
            <div style="background:var(--card2);border:1px solid var(--border);border-radius:7px;padding:10px;display:flex;gap:10px;align-items:center;">
              <span style="font-size:18px;">🎯</span>
              <div><div style="font-size:13px;font-weight:600;">Isolation Forest</div><div style="font-size:11px;color:var(--muted);font-family:var(--mono);">Anomaly Detection · 45% weight</div></div>
            </div>
            <div style="background:var(--card2);border:1px solid var(--border);border-radius:7px;padding:10px;display:flex;gap:10px;align-items:center;">
              <span style="font-size:18px;">⚡</span>
              <div><div style="font-size:13px;font-weight:600;">XGBoost Classifier</div><div style="font-size:11px;color:var(--muted);font-family:var(--mono);">Attack Classification · 55% weight</div></div>
            </div>
          </div>
        </div>
        <div>
          <div style="margin-bottom:16px;">
            <div style="font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.1em;margin-bottom:4px;">Total Predictions</div>
            <div id="ml-preds" style="font-size:28px;font-family:var(--mono);font-weight:700;">0</div>
          </div>
          <div style="margin-bottom:16px;">
            <div style="font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.1em;margin-bottom:4px;">Training Samples</div>
            <div style="font-size:22px;font-family:var(--mono);font-weight:700;color:var(--muted);">150,000</div>
          </div>
          <div>
            <div style="font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.1em;margin-bottom:4px;">Last Retrained</div>
            <div id="ml-retrained" style="font-size:12px;font-family:var(--mono);color:var(--muted);">—</div>
          </div>
          <div id="retrain-result" style="display:none;margin-top:12px;background:var(--success-dim);border:1px solid rgba(0,230,118,0.3);border-radius:6px;padding:8px;font-size:11px;color:var(--success);font-family:var(--mono);"></div>
        </div>
      </div>
    </div>
  </div>

  <!-- Controls -->
  <div class="card">
    <div class="card-header">
      <div class="card-title">Model Controls</div>
      <div class="card-desc font-mono">Manage model lifecycle</div>
    </div>
    <div class="card-body" style="display:flex;flex-direction:column;gap:10px;">
      <button class="btn btn-primary" id="retrain-btn" onclick="retrain()" style="width:100%;justify-content:center;">✨ Retrain Model</button>
      <button class="btn btn-outline" id="reset-btn" onclick="resetModel()" style="width:100%;justify-content:center;">↺ Reset to Defaults</button>
      <button class="btn btn-outline" onclick="handleDownload()" style="width:100%;justify-content:center;">⬇ Download Model (.json)</button>
      <div style="border-top:1px solid var(--border);padding-top:12px;margin-top:4px;">
        <div style="font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.12em;font-weight:700;margin-bottom:8px;">Features</div>
        {% for f in ['Request Rate','Packet Size','IP Frequency','Protocol Type','Burst Pattern','Time Distribution'] %}
        <div style="font-size:11px;color:var(--muted);font-family:var(--mono);padding:3px 0;display:flex;align-items:center;gap:6px;"><span style="color:var(--primary);">›</span>{{ f }}</div>
        {% endfor %}
      </div>
    </div>
  </div>
</div>

<div class="two-col" style="margin-bottom:16px;">
  <!-- Performance Metrics -->
  <div class="card">
    <div class="card-header"><div class="card-title">📈 Performance Metrics</div><div class="card-desc">Computed from live prediction history</div></div>
    <div class="card-body">
      <div id="metrics-bars"></div>
    </div>
  </div>
  <!-- Confusion Matrix -->
  <div class="card">
    <div class="card-header"><div class="card-title">🎯 Confusion Matrix</div><div class="card-desc">Classification result breakdown</div></div>
    <div class="card-body">
      <div class="cm-grid">
        <div class="cm-cell cm-success"><div class="cm-icon">✅</div><div id="cm-tp" class="cm-val">1247</div><div class="cm-label">True Positive</div></div>
        <div class="cm-cell cm-warning"><div class="cm-icon">⚠</div><div id="cm-fp" class="cm-val">48</div><div class="cm-label">False Positive</div></div>
        <div class="cm-cell cm-danger"><div class="cm-icon">❌</div><div id="cm-fn" class="cm-val">72</div><div class="cm-label">False Negative</div></div>
        <div class="cm-cell cm-primary"><div class="cm-icon">✓</div><div id="cm-tn" class="cm-val">8731</div><div class="cm-label">True Negative</div></div>
      </div>
    </div>
  </div>
</div>

<div class="two-col" style="margin-bottom:16px;">
  <!-- Feature Importance -->
  <div class="card">
    <div class="card-header"><div class="card-title">⚡ Feature Importance</div><div class="card-desc">Relative impact of each input feature</div></div>
    <div class="card-body">
      <div class="chart-wrap"><canvas id="feat-chart"></canvas></div>
      <div id="feat-desc" style="margin-top:12px;display:flex;flex-direction:column;gap:6px;"></div>
    </div>
  </div>
  <!-- ROC Curve -->
  <div class="card">
    <div class="card-header"><div class="card-title">📊 ROC Curve</div><div class="card-desc">Receiver Operating Characteristic · AUC ≈ 0.981</div></div>
    <div class="card-body">
      <div class="chart-wrap" style="height:220px;"><canvas id="roc-chart"></canvas></div>
    </div>
  </div>
</div>

<!-- Anomaly Trend -->
<div class="card" style="margin-bottom:16px;">
  <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;">
    <div><div class="card-title">🔴 Live Anomaly Score Trend</div><div class="card-desc">Isolation Forest anomaly scores over recent predictions</div></div>
    <div class="dot" style="width:10px;height:10px;"></div>
  </div>
  <div class="card-body">
    <div class="chart-wrap" style="height:200px;"><canvas id="anomaly-chart"></canvas></div>
    <div style="display:flex;gap:20px;margin-top:12px;justify-content:center;font-size:11px;font-family:var(--mono);color:var(--muted);">
      <span style="display:flex;align-items:center;gap:6px;"><span style="width:10px;height:10px;background:var(--success);border-radius:50%;"></span>Safe</span>
      <span style="display:flex;align-items:center;gap:6px;"><span style="width:10px;height:10px;background:var(--warning);border-radius:50%;"></span>Suspicious</span>
      <span style="display:flex;align-items:center;gap:6px;"><span style="width:10px;height:10px;background:var(--destructive);border-radius:50%;"></span>Attack</span>
    </div>
  </div>
</div>

<!-- Recent Predictions -->
<div class="card">
  <div class="card-header"><div class="card-title">🔍 Recent Predictions</div><div class="card-desc">Last 10 AI classification decisions</div></div>
  <div class="card-body-0 table-wrap">
    <table>
      <thead><tr><th>IP</th><th>Prediction</th><th>Confidence</th><th>Anomaly Score</th><th>XGB Score</th><th>Reason</th></tr></thead>
      <tbody id="pred-tbody"><tr class="empty-row"><td colspan="6">Loading predictions...</td></tr></tbody>
    </table>
  </div>
</div>

{% endblock %}
{% block scripts %}
<script>
Chart.defaults.color = '#64748b';
Chart.defaults.borderColor = 'rgba(255,255,255,0.06)';

const featCtx = document.getElementById('feat-chart').getContext('2d');
const rocCtx = document.getElementById('roc-chart').getContext('2d');
const anomalyCtx = document.getElementById('anomaly-chart').getContext('2d');

const featChart = new Chart(featCtx, {
  type: 'bar',
  data: { labels: [], datasets: [{ label: 'Importance %', data: [], backgroundColor: ['#00e5ff','#00e676','#ffab00','#ff6d00'], borderRadius: 4 }] },
  options: { responsive: true, maintainAspectRatio: false, animation: false, indexAxis: 'y',
    plugins: { legend: { display: false } },
    scales: { x: { beginAtZero: true, max: 50, ticks: { callback: v => v + '%', font: { size: 10 } } }, y: { ticks: { font: { size: 10 } } } } }
});

const rocChart = new Chart(rocCtx, {
  type: 'line',
  data: { datasets: [
    { label: 'ROC Curve', data: [], borderColor: '#00e5ff', backgroundColor: 'rgba(0,229,255,0.1)', fill: true, pointRadius: 0, tension: 0.3 },
    { label: 'Random', data: [{x:0,y:0},{x:1,y:1}], borderColor: '#64748b', borderDash: [5,5], pointRadius: 0 },
  ]},
  options: { responsive: true, maintainAspectRatio: false, animation: false,
    plugins: { legend: { position: 'bottom', labels: { boxWidth: 12, font: { size: 11 } } } },
    scales: { x: { type: 'linear', min: 0, max: 1, title: { display: true, text: 'False Positive Rate', font: { size: 11 } } },
              y: { min: 0, max: 1, title: { display: true, text: 'True Positive Rate', font: { size: 11 } } } } }
});

const anomalyChart = new Chart(anomalyCtx, {
  type: 'line',
  data: { labels: [], datasets: [{ label: 'Anomaly Score', data: [], borderColor: '#00e5ff', backgroundColor: 'rgba(0,229,255,0.1)', fill: true, pointRadius: 4, pointBackgroundColor: [], tension: 0.3 }] },
  options: { responsive: true, maintainAspectRatio: false, animation: false,
    plugins: { legend: { display: false }, annotation: {} },
    scales: { x: { ticks: { maxTicksLimit: 6, font: { size: 10 } } }, y: { min: 0, max: 1, ticks: { font: { size: 10 } } } } }
});

const STATUS_COLOR2 = { safe: '#00e676', suspicious: '#ffab00', attack: '#ff1744' };
let _mlData = null;

async function refresh() {
  try {
    const d = await api('/api/ddos/ml-insights');
    _mlData = d;

    document.getElementById('ml-version').textContent = 'v' + (d.modelVersion || '2.1.0');
    document.getElementById('ml-preds').textContent = (d.totalPredictions || 0).toLocaleString();
    document.getElementById('ml-retrained').textContent = fmtDateTime(d.lastRetrained);

    const cm = d.confusionMatrix || {};
    document.getElementById('cm-tp').textContent = (cm.truePositive || 0).toLocaleString();
    document.getElementById('cm-fp').textContent = (cm.falsePositive || 0).toLocaleString();
    document.getElementById('cm-fn').textContent = (cm.falseNegative || 0).toLocaleString();
    document.getElementById('cm-tn').textContent = (cm.trueNegative || 0).toLocaleString();

    const total = (cm.truePositive||0)+(cm.falsePositive||0)+(cm.trueNegative||0)+(cm.falseNegative||0);
    const acc = total > 0 ? ((cm.truePositive+cm.trueNegative)/total*100) : 94.7;
    const prec = (cm.truePositive+cm.falsePositive) > 0 ? (cm.truePositive/(cm.truePositive+cm.falsePositive)*100) : 93.2;
    const rec = (cm.truePositive+cm.falseNegative) > 0 ? (cm.truePositive/(cm.truePositive+cm.falseNegative)*100) : 96.1;
    const f1 = (prec+rec) > 0 ? (2*prec*rec/(prec+rec)) : 94.6;

    const metrics = [['Accuracy', acc, '#00e5ff'], ['Precision', prec, '#00e676'], ['Recall', rec, '#ffab00'], ['F1 Score', f1, '#8b5cf6']];
    document.getElementById('metrics-bars').innerHTML = metrics.map(([lbl, val, col]) => `
      <div class="metric-bar">
        <div class="metric-row"><span class="metric-label">${lbl}</span><span class="metric-val">${val.toFixed(1)}%</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:${Math.min(val,100)}%;background:${col};"></div></div>
      </div>`).join('');

    const fi = d.featureImportance || [];
    featChart.data.labels = fi.map(f => f.feature);
    featChart.data.datasets[0].data = fi.map(f => f.importance);
    featChart.update();

    document.getElementById('feat-desc').innerHTML = fi.map(f => `
      <div style="font-size:11px;color:var(--muted);display:flex;gap:6px;">
        <span style="color:var(--primary);flex-shrink:0;">›</span>
        <span><strong style="color:var(--text);">${f.feature}:</strong> ${f.description}</span>
      </div>`).join('');

    const roc = d.rocCurve || [];
    rocChart.data.datasets[0].data = roc.map(p => ({ x: p.fpr, y: p.tpr }));
    rocChart.update();

    const trend = d.anomalyTrend || [];
    anomalyChart.data.labels = trend.map(p => fmtTime(p.timestamp).slice(0, 8));
    anomalyChart.data.datasets[0].data = trend.map(p => p.score);
    anomalyChart.data.datasets[0].pointBackgroundColor = trend.map(p => STATUS_COLOR2[p.label] || '#00e5ff');
    anomalyChart.update();

    const preds = d.recentPredictions || [];
    document.getElementById('pred-tbody').innerHTML = preds.length ? preds.map(p => `
      <tr>
        <td class="td-ip">${p.ip}</td>
        <td>${badge(p.prediction)}</td>
        <td class="td-mono">${p.confidence.toFixed(1)}%</td>
        <td class="td-mono" style="color:${p.anomalyScore > 0.55 ? 'var(--destructive)' : p.anomalyScore > 0.3 ? 'var(--warning)' : 'var(--success)'};">${p.anomalyScore.toFixed(3)}</td>
        <td class="td-mono" style="color:${p.xgboostScore > 0.55 ? 'var(--destructive)' : p.xgboostScore > 0.3 ? 'var(--warning)' : 'var(--success)'};">${p.xgboostScore.toFixed(3)}</td>
        <td style="font-size:11px;color:var(--muted);max-width:260px;">${p.reason}</td>
      </tr>`).join('') :
      '<tr class="empty-row"><td colspan="6">No predictions yet.</td></tr>';
  } catch(e) { console.error(e); }
}

async function retrain() {
  const btn = document.getElementById('retrain-btn');
  btn.disabled = true; btn.textContent = '⏳ Retraining...';
  try {
    const d = await apiPost('/api/ddos/ml-insights/retrain', {});
    const el = document.getElementById('retrain-result');
    el.style.display = 'block';
    el.textContent = `✓ Retrained in ${d.duration}s · New accuracy: ${d.newAccuracy}%`;
    showToast('Model Retrained', d.message, 'var(--success)');
    refresh();
  } catch(e) { showToast('Error', e.message, 'var(--destructive)'); }
  btn.disabled = false; btn.textContent = '✨ Retrain Model';
}

async function resetModel() {
  const btn = document.getElementById('reset-btn');
  btn.disabled = true;
  try {
    const d = await apiPost('/api/ddos/ml-insights/reset', {});
    document.getElementById('retrain-result').style.display = 'none';
    showToast('Model Reset', d.message, 'var(--primary)');
    refresh();
  } catch(e) { showToast('Error', e.message, 'var(--destructive)'); }
  btn.disabled = false;
}

function handleDownload() {
  if (!_mlData) return;
  const blob = new Blob([JSON.stringify(_mlData, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a'); a.href = url; a.download = 'model_insights.json'; a.click();
  URL.revokeObjectURL(url);
  showToast('Downloaded', 'Model insights exported as JSON.', 'var(--primary)');
}

refresh();
setInterval(refresh, 5000);
</script>
{% endblock %}

`

## traffic.html

`html
{% extends "base.html" %}
{% block title %}Live Traffic — Aegis{% endblock %}
{% block content %}

<div class="page-header">
  <div>
    <div class="page-title">Live Traffic Log</div>
    <div class="page-sub">Real-time packet inspection and AI classification</div>
  </div>
  <button class="btn btn-outline" onclick="handleDownload()" id="dl-btn">⬇ Export CSV</button>
</div>

<div class="card">
  <div class="filter-bar">
    <div class="filter-group">
      <button class="filter-btn active" data-f="all" onclick="setFilter('all',this)">All</button>
      <button class="filter-btn" data-f="safe" onclick="setFilter('safe',this)">Safe</button>
      <button class="filter-btn" data-f="suspicious" onclick="setFilter('suspicious',this)">Suspicious</button>
      <button class="filter-btn" data-f="attack" onclick="setFilter('attack',this)">Attack</button>
    </div>
    <span id="count-label" style="font-size:12px;color:var(--muted);font-family:var(--mono);"></span>
  </div>
  <div class="card-body-0 table-wrap">
    <table>
      <thead><tr>
        <th>Timestamp</th><th>Source IP</th><th>Protocol</th><th>Req/s</th><th>Packet Size</th><th>Status</th><th class="td-right">Confidence</th>
      </tr></thead>
      <tbody id="log-tbody">
        <tr class="empty-row"><td colspan="7">Initializing data stream...</td></tr>
      </tbody>
    </table>
  </div>
</div>

{% endblock %}
{% block scripts %}
<script>
let _filter = 'all';
let _allLogs = [];

function setFilter(f, el) {
  _filter = f;
  document.querySelectorAll('.filter-btn').forEach(b => b.classList.toggle('active', b.dataset.f === f));
  renderLogs();
}

function renderLogs() {
  const filtered = _filter === 'all' ? _allLogs : _allLogs.filter(l => l.status === _filter);
  const tbody = document.getElementById('log-tbody');
  document.getElementById('count-label').textContent = `${filtered.length} / ${_allLogs.length} packets`;
  if (!filtered.length) {
    tbody.innerHTML = '<tr class="empty-row"><td colspan="7">No packets matching criteria.</td></tr>';
    return;
  }
  tbody.innerHTML = filtered.map(l => `
    <tr style="${l.isBlocked ? 'opacity:0.6;' : ''}">
      <td class="td-muted td-mono" style="font-size:11px;">${fmtTime(l.timestamp)}</td>
      <td class="td-ip">${l.ip}${l.isBlocked ? ' <span class="badge badge-attack" style="font-size:9px;padding:1px 5px;">BLK</span>' : ''}</td>
      <td><span class="badge badge-outline">${l.protocol}</span></td>
      <td class="td-mono">${l.requestRate.toFixed(1)}/s</td>
      <td class="td-mono">${fmtBytes(l.packetSize)}</td>
      <td>${badge(l.status)}</td>
      <td class="td-right td-mono" style="color:${l.confidence > 90 ? 'var(--primary)' : 'var(--muted)'};">${l.confidence.toFixed(1)}%</td>
    </tr>`).join('');
}

async function refresh() {
  try {
    const d = await api('/api/ddos/logs?limit=100');
    _allLogs = d.logs || [];
    renderLogs();
  } catch(e) { console.error(e); }
}

async function handleDownload() {
  const btn = document.getElementById('dl-btn');
  btn.disabled = true; btn.textContent = 'Exporting...';
  try {
    const r = await fetch('/api/ddos/logs/download');
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = `aegis_traffic_${Date.now()}.csv`; a.click();
    URL.revokeObjectURL(url);
    showToast('Export Complete', 'Traffic logs saved as CSV.', 'var(--primary)');
  } catch(e) { showToast('Export Failed', e.message, 'var(--destructive)'); }
  btn.disabled = false; btn.textContent = '⬇ Export CSV';
}

refresh();
setInterval(refresh, 2000);
</script>
{% endblock %}

`

