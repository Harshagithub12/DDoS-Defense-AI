# Aegis — AI DDoS Detection System

A real-time DDoS detection and mitigation dashboard powered by a **hybrid Isolation Forest + XGBoost model**, built as a single Python Flask application with no external database.

---

## What It Does

- Continuously generates simulated network traffic (every 400 ms)
- Classifies each packet as **Safe**, **Suspicious**, or **Attack** using AI
- Automatically blocks attacking IPs and raises security alerts
- Visualizes everything in a dark cybersecurity-themed dashboard
- Lets you toggle a live attack simulation to stress-test the system
- Provides ML Insights including confusion matrix, ROC curve, feature importance and anomaly trend

## Tech Stack

| Layer    | Technology                                |
|----------|-------------------------------------------|
| Backend  | Python 3.11 · Flask 3                     |
| Frontend | HTML5 · CSS3 · Vanilla JavaScript         |
| Charts   | Chart.js 4 (CDN, no build step)           |
| Storage  | In-memory only (Python `deque` + `dict`)  |
| Fonts    | Rajdhani + Fira Code (Google Fonts CDN)   |

---

## Running on Windows (localhost)

### Prerequisites

Make sure you have **Python 3.11+** installed.  
Download from [https://www.python.org/downloads/](https://www.python.org/downloads/).  
During installation, check **"Add Python to PATH"**.

Open **Command Prompt** (`Win+R` → `cmd`) or **PowerShell** to run the commands below.

---

### Step 1 — Clone or download the project

```cmd
git clone <your-repo-url>
cd <project-folder>
```

Or just unzip the downloaded project folder and open a terminal inside it.

---

### Step 2 — Create a virtual environment

```cmd
python -m venv venv
```

Activate it:

```cmd
venv\Scripts\activate
```

You should see `(venv)` at the start of your prompt.

---

### Step 3 — Install dependencies

```cmd
pip install -r flask-app\requirements.txt
```

---

### Step 4 — Run the app

```cmd
cd flask-app
python app.py
```

You should see:

```
 * Running on http://127.0.0.1:5000
```

---

### Step 5 — Open in browser

Navigate to: **[http://localhost:5000](http://localhost:5000)**

That's it — no build step, no Node.js, no database needed.

---

## Running on macOS / Linux

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r flask-app/requirements.txt
cd flask-app
python app.py
```

Open **[http://localhost:5000](http://localhost:5000)** in your browser.

---

## Pages

| URL               | Description                               |
|-------------------|-------------------------------------------|
| `/`               | Dashboard — stats, charts, live feed      |
| `/traffic`        | Live traffic log with filtering & export  |
| `/alerts`         | Security alert stream                     |
| `/blocked`        | Firewall blocklist with unblock controls  |
| `/ml`             | ML model internals and explainability     |

---

## API Endpoints

All endpoints are served by the same Flask process on port 5000.

| Method | Endpoint                          | Description                    |
|--------|-----------------------------------|--------------------------------|
| GET    | `/api/ddos/stats`                 | Traffic & detection statistics |
| GET    | `/api/ddos/logs?limit=N`          | Latest N traffic logs          |
| GET    | `/api/ddos/logs/download`         | Download all logs as CSV       |
| GET    | `/api/ddos/alerts?limit=N`        | Latest N security alerts       |
| GET    | `/api/ddos/blocked`               | All blocked IPs                |
| DELETE | `/api/ddos/blocked`               | Clear entire blocklist         |
| DELETE | `/api/ddos/blocked/<ip>`          | Unblock a specific IP          |
| POST   | `/api/ddos/simulate`              | Toggle attack simulation       |
| GET    | `/api/ddos/simulate/status`       | Simulation on/off status       |
| GET    | `/api/ddos/chart-data`            | Chart data + IP distribution   |
| GET    | `/api/ddos/ml-insights`           | Full ML model insights         |
| POST   | `/api/ddos/ml-insights/retrain`   | Simulate model retraining      |
| POST   | `/api/ddos/ml-insights/reset`     | Reset model to factory state   |

---

## Stopping the App

Press `Ctrl+C` in the terminal.

To deactivate the virtual environment when done:

```cmd
deactivate
```

---

## Project Structure

```
flask-app/
├── app.py               <- Flask app (backend + API, all in one file)
├── requirements.txt     <- Python dependencies (Flask only)
├── templates/
│   ├── base.html        <- Shared layout (sidebar + header)
│   ├── dashboard.html   <- Main dashboard
│   ├── traffic.html     <- Traffic log
│   ├── alerts.html      <- Security alerts
│   ├── blocked.html     <- Blocked IPs
│   └── ml.html          <- ML Insights
└── static/
    ├── style.css        <- Dark cybersecurity theme
    └── app.js           <- Shared utilities
```

---

## Notes

- All data is **in-memory** and resets when the server restarts — by design, no database.
- The attack simulation is toggled via the **"Simulate Attack"** button in the top-right corner.
- Google Fonts and Chart.js load from CDN — an internet connection is needed on first load (cached after).
