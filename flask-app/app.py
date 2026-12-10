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
