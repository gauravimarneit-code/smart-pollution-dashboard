"""Machine-learning layer for the Smart Pollution Tracking Dashboard.

Three models, all scikit-learn, trained on the readings stored in SQLite:

1. Forecast   - GradientBoostingRegressor predicts PM2.5 for the next N hours
                per location (lag features + hour-of-day cycle). A Ridge
                regression is trained as a baseline and both are compared.
2. Classifier - RandomForestClassifier labels a reading as an AQI category
                (Good / Moderate / Unhealthy / Hazardous) from PM2.5, PM10,
                CO2 and temperature.
3. Anomaly    - IsolationForest flags unusual sensor readings.

Models are trained at startup (fast: a few thousand rows), kept in memory and
saved to MODEL_DIR with joblib so they can be inspected or reused.
"""
from __future__ import annotations

import math
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor, IsolationForest, RandomForestClassifier
from sklearn.linear_model import Ridge
from sklearn.metrics import accuracy_score, mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split

MODEL_DIR = Path(os.getenv("MODEL_DIR", "/data/models"))
LAGS = (1, 2, 3, 6, 12, 24)
MIN_ROWS_PER_LOCATION = 40

# Simplified AQI bands based on PM2.5 (ug/m3) - good enough for a demo.
AQI_LABELS = ["Good", "Moderate", "Unhealthy", "Hazardous"]


def aqi_class_from_pm25(pm25: float) -> int:
    if pm25 <= 30:
        return 0
    if pm25 <= 60:
        return 1
    if pm25 <= 90:
        return 2
    return 3


class MLEngine:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.forecast_models: dict[str, GradientBoostingRegressor] = {}
        self.classifier: RandomForestClassifier | None = None
        self.anomaly: IsolationForest | None = None
        self.metrics: dict = {}
        self.trained_at: str | None = None

    # ------------------------------------------------------------------ data
    @staticmethod
    def _hourly(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
        """Resample each location to a regular hourly PM2.5 series."""
        out = {}
        df = df.copy()
        df["recorded_at"] = pd.to_datetime(df["recorded_at"])
        for loc, g in df.groupby("location"):
            s = (
                g.set_index("recorded_at")[["pm25", "temperature"]]
                .resample("1h")
                .mean()
                .interpolate(limit_direction="both")
            )
            out[loc] = s
        return out

    @staticmethod
    def _features(series: pd.DataFrame) -> pd.DataFrame:
        f = pd.DataFrame(index=series.index)
        for lag in LAGS:
            f[f"lag_{lag}"] = series["pm25"].shift(lag)
        f["roll_mean_6"] = series["pm25"].shift(1).rolling(6).mean()
        f["temp"] = series["temperature"].shift(1)
        hour = series.index.hour
        f["hour_sin"] = np.sin(2 * math.pi * hour / 24)
        f["hour_cos"] = np.cos(2 * math.pi * hour / 24)
        return f

    # -------------------------------------------------------------- training
    def train(self, df: pd.DataFrame) -> dict:
        with self._lock:
            metrics: dict = {"rows": int(len(df))}
            if len(df) < 100:
                self.metrics = {"error": "Not enough data to train", **metrics}
                return self.metrics

            # ---- 1. forecasting (per location) -----------------------------
            self.forecast_models = {}
            forecast_metrics = {}
            for loc, series in self._hourly(df).items():
                feats = self._features(series)
                data = feats.assign(y=series["pm25"]).dropna()
                if len(data) < MIN_ROWS_PER_LOCATION:
                    continue
                split = int(len(data) * 0.8)  # chronological split, no shuffling
                train, test = data.iloc[:split], data.iloc[split:]
                X_tr, y_tr = train.drop(columns="y"), train["y"]
                X_te, y_te = test.drop(columns="y"), test["y"]

                gbr = GradientBoostingRegressor(n_estimators=200, max_depth=3, learning_rate=0.05, random_state=42)
                gbr.fit(X_tr, y_tr)
                ridge = Ridge(alpha=1.0).fit(X_tr, y_tr)
                naive_mae = mean_absolute_error(y_te, X_te["lag_1"])  # "same as last hour"

                forecast_metrics[loc] = {
                    "gradient_boosting_mae": round(mean_absolute_error(y_te, gbr.predict(X_te)), 2),
                    "gradient_boosting_r2": round(r2_score(y_te, gbr.predict(X_te)), 3),
                    "ridge_mae": round(mean_absolute_error(y_te, ridge.predict(X_te)), 2),
                    "naive_last_value_mae": round(naive_mae, 2),
                    "train_points": int(len(train)),
                    "test_points": int(len(test)),
                }
                # refit on everything before serving forecasts
                gbr.fit(data.drop(columns="y"), data["y"])
                self.forecast_models[loc] = gbr
            metrics["forecast"] = forecast_metrics

            # ---- 2. AQI classifier -----------------------------------------
            X = df[["pm25", "pm10", "co2", "temperature"]].to_numpy()
            y = np.array([aqi_class_from_pm25(v) for v in df["pm25"]])
            if len(set(y)) > 1:
                strat = y if min(np.bincount(y)[np.nonzero(np.bincount(y))]) >= 2 else None
                X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42, stratify=strat)
                # Train WITHOUT pm25 as an input to avoid a trivially perfect model:
                # the classifier must infer the band from the other sensors.
                cols = [1, 2, 3]
                rf = RandomForestClassifier(n_estimators=150, max_depth=8, random_state=42, class_weight="balanced")
                rf.fit(X_tr[:, cols], y_tr)
                metrics["classifier"] = {
                    "accuracy": round(accuracy_score(y_te, rf.predict(X_te[:, cols])), 3),
                    "classes": [AQI_LABELS[i] for i in sorted(set(y))],
                    "inputs": ["pm10", "co2", "temperature"],
                    "note": "Predicts the PM2.5 AQI band from the other sensors (PM2.5 hidden).",
                }
                rf.fit(X[:, cols], y)
                self.classifier = rf

            # ---- 3. anomaly detection --------------------------------------
            iso = IsolationForest(n_estimators=150, contamination=0.02, random_state=42)
            iso.fit(X)
            self.anomaly = iso
            flagged = int((iso.predict(X) == -1).sum())
            metrics["anomaly"] = {"training_flagged": flagged, "contamination": 0.02}

            self.metrics = metrics
            self.trained_at = datetime.now().isoformat(timespec="seconds")
            self._save()
            return metrics

    def _save(self) -> None:
        try:
            MODEL_DIR.mkdir(parents=True, exist_ok=True)
            joblib.dump(
                {"forecast": self.forecast_models, "classifier": self.classifier, "anomaly": self.anomaly},
                MODEL_DIR / "models.joblib",
            )
        except OSError:
            pass  # read-only filesystem on some clouds: models stay in memory

    # ------------------------------------------------------------ inference
    def forecast(self, df: pd.DataFrame, location: str, hours: int = 6) -> dict:
        model = self.forecast_models.get(location)
        if model is None:
            raise KeyError(location)
        series = self._hourly(df[df["location"] == location])[location]
        history = series.copy()
        last_temp = float(history["temperature"].iloc[-1])
        preds = []
        for _ in range(hours):
            nxt_time = history.index[-1] + timedelta(hours=1)
            row = pd.DataFrame(
                {"pm25": [np.nan], "temperature": [last_temp]}, index=[nxt_time]
            )
            tmp = pd.concat([history, row])
            feats = self._features(tmp).iloc[[-1]]
            value = float(max(0.0, model.predict(feats)[0]))
            preds.append({"time": nxt_time.isoformat(timespec="minutes"), "pm25": round(value, 1),
                          "category": AQI_LABELS[aqi_class_from_pm25(value)]})
            history = pd.concat([history, pd.DataFrame({"pm25": [value], "temperature": [last_temp]}, index=[nxt_time])])
        return {"location": location, "hours": hours, "predictions": preds}

    def classify(self, pm10: float, co2: float, temperature: float) -> dict:
        if self.classifier is None:
            raise RuntimeError("Classifier not trained")
        x = np.array([[pm10, co2, temperature]])
        proba = self.classifier.predict_proba(x)[0]
        classes = self.classifier.classes_
        best = int(classes[int(np.argmax(proba))])
        return {
            "category": AQI_LABELS[best],
            "probabilities": {AQI_LABELS[int(c)]: round(float(p), 3) for c, p in zip(classes, proba)},
        }

    def anomalies(self, df: pd.DataFrame, limit: int = 10) -> list[dict]:
        if self.anomaly is None or df.empty:
            return []
        X = df[["pm25", "pm10", "co2", "temperature"]].to_numpy()
        scores = self.anomaly.decision_function(X)
        flags = self.anomaly.predict(X) == -1
        out = df.assign(score=scores)[flags].sort_values("score").head(limit)
        return [
            {
                "id": int(r.id), "location": r.location, "pm25": r.pm25, "pm10": r.pm10, "co2": r.co2,
                "temperature": r.temperature, "recorded_at": r.recorded_at, "anomaly_score": round(float(r.score), 3),
            }
            for r in out.itertuples()
        ]

    def is_anomaly(self, pm25: float, pm10: float, co2: float, temperature: float) -> bool:
        if self.anomaly is None:
            return False
        return bool(self.anomaly.predict(np.array([[pm25, pm10, co2, temperature]]))[0] == -1)


engine = MLEngine()
