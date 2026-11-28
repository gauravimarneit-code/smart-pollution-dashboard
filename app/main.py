from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import math
import os
import random
import sqlite3
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.ml import AQI_LABELS, aqi_class_from_pm25, engine

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("DB_PATH", "/data/pollution.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

LOCATIONS = {
    # name: (base PM2.5, daily swing, base CO2)
    "City Center": (55, 22, 620),
    "Industrial Area": (80, 28, 760),
    "Green Park": (22, 9, 450),
    "Highway": (68, 30, 700),
}


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location TEXT NOT NULL,
                pm25 REAL NOT NULL,
                pm10 REAL NOT NULL,
                co2 REAL NOT NULL,
                temperature REAL NOT NULL,
                recorded_at TEXT NOT NULL
            )
        """)
        count = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
        if count == 0:
            seed_demo_history(conn, hours=24 * 30)


def seed_demo_history(conn, hours: int):
    """Generate realistic demo data: rush-hour peaks, location baselines,
    hour-to-hour persistence and a few injected spikes (for anomaly detection)."""
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    rng = random.Random(7)
    for name, (base, swing, base_co2) in LOCATIONS.items():
        level = 0.0
        for i in range(hours):
            t = now - timedelta(hours=hours - 1 - i)
            h = t.hour
            rush = math.exp(-((h - 8) ** 2) / 8) + 1.1 * math.exp(-((h - 19) ** 2) / 8)
            level = 0.75 * level + rng.gauss(0, 5)          # autocorrelated noise
            pm25 = max(3.0, base + swing * (rush - 0.4) + level)
            if rng.random() < 0.01:                          # rare pollution spike
                pm25 *= rng.uniform(1.8, 2.5)
            pm10 = max(5.0, pm25 * rng.uniform(1.45, 1.9) + rng.gauss(0, 4))
            co2 = max(380.0, base_co2 + 120 * rush + rng.gauss(0, 30))
            temp = 29 + 6 * math.sin((h - 9) / 24 * 2 * math.pi) + rng.gauss(0, 0.6)
            conn.execute(
                """INSERT INTO readings (location, pm25, pm10, co2, temperature, recorded_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (name, round(pm25, 1), round(pm10, 1), round(co2), round(temp, 1),
                 t.isoformat(timespec="seconds")),
            )


def load_df() -> pd.DataFrame:
    with connect() as conn:
        return pd.read_sql_query("SELECT * FROM readings ORDER BY recorded_at", conn)


def train_models():
    return engine.train(load_df())


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    train_models()
    yield


app = FastAPI(title="Smart Pollution Tracking Dashboard", version="2.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


class Reading(BaseModel):
    location: str = Field(min_length=1, max_length=80)
    pm25: float = Field(ge=0, le=2000)
    pm10: float = Field(ge=0, le=3000)
    co2: float = Field(ge=0, le=10000)
    temperature: float = Field(ge=-50, le=80)


class ClassifyRequest(BaseModel):
    pm10: float = Field(ge=0, le=3000)
    co2: float = Field(ge=0, le=10000)
    temperature: float = Field(ge=-50, le=80)


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/api/readings")
def get_readings(limit: int = 100):
    limit = max(1, min(limit, 500))
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM readings ORDER BY recorded_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


@app.get("/api/summary")
def summary():
    with connect() as conn:
        row = conn.execute("""
            SELECT AVG(pm25) pm25, AVG(pm10) pm10, AVG(co2) co2,
                   AVG(temperature) temperature, COUNT(*) count
            FROM readings
        """).fetchone()
        latest = conn.execute("""
            SELECT location, pm25, pm10, co2, temperature, recorded_at
            FROM readings ORDER BY recorded_at DESC LIMIT 1
        """).fetchone()
    return {"averages": dict(row), "latest": dict(latest) if latest else None}


@app.post("/api/readings", status_code=201)
def add_reading(reading: Reading):
    anomalous = engine.is_anomaly(reading.pm25, reading.pm10, reading.co2, reading.temperature)
    with connect() as conn:
        cur = conn.execute("""
            INSERT INTO readings (location, pm25, pm10, co2, temperature, recorded_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (reading.location, reading.pm25, reading.pm10, reading.co2,
              reading.temperature, datetime.now().isoformat(timespec="seconds")))
        new_id = cur.lastrowid
    return {
        "message": "Reading saved",
        "id": new_id,
        "aqi_category": AQI_LABELS[aqi_class_from_pm25(reading.pm25)],
        "anomaly": anomalous,
    }


@app.post("/api/demo-reading")
def add_demo_reading():
    name = random.choice(list(LOCATIONS))
    base, swing, base_co2 = LOCATIONS[name]
    pm25 = round(max(3, random.gauss(base, swing * 0.7)), 1)
    sample = Reading(
        location=name,
        pm25=pm25,
        pm10=round(pm25 * random.uniform(1.45, 1.9), 1),
        co2=round(random.gauss(base_co2 + 60, 40)),
        temperature=round(random.uniform(24, 38), 1),
    )
    return add_reading(sample)


# ----------------------------------------------------------------- ML routes
@app.get("/api/ml/forecast")
def ml_forecast(location: str = Query(...), hours: int = Query(6, ge=1, le=24)):
    """Forecast PM2.5 for the next `hours` hours at one location."""
    try:
        return engine.forecast(load_df(), location, hours)
    except KeyError:
        raise HTTPException(404, f"No trained forecast model for '{location}'. Known: {list(engine.forecast_models)}")


@app.get("/api/ml/forecast-all")
def ml_forecast_all(hours: int = Query(6, ge=1, le=24)):
    df = load_df()
    return [engine.forecast(df, loc, hours) for loc in engine.forecast_models]


@app.post("/api/ml/classify")
def ml_classify(req: ClassifyRequest):
    """Predict the AQI band from PM10, CO2 and temperature."""
    try:
        return engine.classify(req.pm10, req.co2, req.temperature)
    except RuntimeError as e:
        raise HTTPException(503, str(e))


@app.get("/api/ml/anomalies")
def ml_anomalies(limit: int = Query(10, ge=1, le=100)):
    """Most unusual stored readings according to the IsolationForest."""
    return engine.anomalies(load_df(), limit)


@app.get("/api/ml/models")
def ml_models():
    """Model metrics from the latest training run."""
    return {"trained_at": engine.trained_at, "metrics": engine.metrics}


@app.post("/api/ml/retrain")
def ml_retrain():
    """Re-train all models on the data currently in the database."""
    return {"trained_at": datetime.now().isoformat(timespec="seconds"), "metrics": train_models()}


@app.get("/health")
def health():
    return {"status": "healthy", "models_trained": bool(engine.forecast_models)}
