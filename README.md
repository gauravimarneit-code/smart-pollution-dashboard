# Smart Pollution Tracking Dashboard (v2 - with Machine Learning)

A Docker-ready cloud computing mini project: an air-pollution monitoring dashboard with
**three machine-learning models** and ready-made **cloud deployment configs**.

## What's new in v2
| Model | Algorithm | What it does |
|---|---|---|
| PM2.5 forecast | Gradient Boosting (Ridge + "last value" baselines for comparison) | Predicts PM2.5 for the next 1-24 hours per location, using lag features and time-of-day |
| AQI classifier | Random Forest | Predicts the air-quality band (Good / Moderate / Unhealthy / Hazardous) from PM10, CO2 and temperature |
| Anomaly detection | Isolation Forest | Flags unusual sensor readings (also checked on every new `POST /api/readings`) |

Models train automatically at startup (a few seconds) on the data in SQLite, and can be
re-trained from the dashboard (**Retrain** button) or with `POST /api/ml/retrain`.
Metrics are shown on the dashboard and at `GET /api/ml/models`.

> **Important:** The project starts with *generated demo data* (30 days of hourly readings with
> rush-hour patterns). It is not connected to real sensors. The ML results are only as meaningful
> as the data - for real use, send real sensor readings to `POST /api/readings` and retrain.

## Run locally with Docker
```bash
docker compose up --build -d
```
Open http://localhost:8000 (dashboard) and http://localhost:8000/docs (API docs).
Stop: `docker compose down` (add `-v` to also delete saved data).

## API
- `GET  /health`
- `GET  /api/summary`, `GET /api/readings?limit=40`
- `POST /api/readings` - body: `{"location":"Campus Gate","pm25":28.5,"pm10":54.2,"co2":510,"temperature":29.4}`
  (response now includes `aqi_category` and `anomaly`)
- `POST /api/demo-reading`
- `GET  /api/ml/forecast?location=Highway&hours=12`
- `GET  /api/ml/forecast-all?hours=6`
- `POST /api/ml/classify` - body: `{"pm10":120,"co2":750,"temperature":32}`
- `GET  /api/ml/anomalies?limit=10`
- `GET  /api/ml/models` - training metrics
- `POST /api/ml/retrain`

## Deploy to the cloud
See **DEPLOYMENT.md** for step-by-step instructions for Render (easiest, free), Google Cloud Run,
Fly.io and AWS EC2.

## Project layout
```
app/main.py        FastAPI app, database, REST + ML routes
app/ml.py          ML models (training, forecasting, classification, anomalies)
app/static/        Dashboard (HTML/CSS/JS + Chart.js)
Dockerfile         Cloud-ready image (non-root user, $PORT support, health check)
compose.yaml       Local run with a persistent volume
render.yaml        Render blueprint
fly.toml           Fly.io config
deploy/            Cloud Run and AWS EC2 scripts
```
