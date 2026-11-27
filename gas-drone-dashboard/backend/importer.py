import csv
import hashlib
import shutil
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
from keras.models import load_model

from config import ARCHIVE_DIR, INCOMING_DIR, REQUIRED_COLUMNS
from db import connect


MODEL_DIR = Path(__file__).resolve().parent / "models"
MODEL_PATH = MODEL_DIR / "tuned_bilstm.keras"
FEATURE_SCALER_PATH = MODEL_DIR / "feature_scaler.pkl"
TARGET_SCALER_PATH = MODEL_DIR / "target_scaler.pkl"

MODEL_SEQUENCE_LENGTH = 10

GAS_LABELS = [
    ("CO / combustion gases", "mq7"),
    ("LPG / smoke vapors", "mq2"),
    ("Air-quality toxins", "mq135"),
]

GAS_CLASS_LABELS = [
    "Air-quality toxins",
    "LPG / smoke vapors",
    "CO / combustion gases",
]

_model = None
_feature_scaler = None
_target_scaler = None


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def risk_for_concentration(value):
    if value >= 620:
        return "Danger"
    if value >= 380:
        return "Warning"
    return "Safe"


def concentration(row):
    return max(float(row["mq135"]), float(row["mq2"]), float(row["mq7"]))


def load_ai_model():
    global _model, _feature_scaler, _target_scaler

    if _model is not None and _feature_scaler is not None and _target_scaler is not None:
        return _model, _feature_scaler, _target_scaler

    if not MODEL_PATH.exists():
        raise FileNotFoundError(f"Keras model not found: {MODEL_PATH}")

    if not FEATURE_SCALER_PATH.exists():
        raise FileNotFoundError(f"Feature scaler not found: {FEATURE_SCALER_PATH}")

    if not TARGET_SCALER_PATH.exists():
        raise FileNotFoundError(f"Target scaler not found: {TARGET_SCALER_PATH}")

    _model = load_model(MODEL_PATH)
    _feature_scaler = joblib.load(FEATURE_SCALER_PATH)
    _target_scaler = joblib.load(TARGET_SCALER_PATH)

    print(f"AI model loaded from: {MODEL_PATH}")

    return _model, _feature_scaler, _target_scaler


def build_model_features(readings):
    ordered = sorted(readings, key=lambda row: row["timestamp"])

    feature_rows = []
    for row in ordered:
        feature_rows.append(
            [
                float(row["mq135"]),
                float(row["mq2"]),
                float(row["mq7"]),
                float(row["temperature"]),
                float(row["humidity"]),
            ]
        )

    if not feature_rows:
        raise ValueError("No readings available for prediction")

    if len(feature_rows) >= MODEL_SEQUENCE_LENGTH:
        feature_rows = feature_rows[-MODEL_SEQUENCE_LENGTH:]
    else:
        padding = [feature_rows[0]] * (MODEL_SEQUENCE_LENGTH - len(feature_rows))
        feature_rows = padding + feature_rows

    return np.array(feature_rows, dtype=float)


def label_from_prediction(predicted_value):
    if isinstance(predicted_value, np.ndarray):
        predicted_value = predicted_value.flatten()

    if len(predicted_value) > 1:
        class_index = int(np.argmax(predicted_value))
        confidence = float(np.max(predicted_value))

        if confidence > 1:
            confidence = confidence / 100

        label = GAS_CLASS_LABELS[class_index] if class_index < len(GAS_CLASS_LABELS) else "Unknown gas"
        return label, confidence

    value = float(predicted_value[0])

    rounded_value = int(round(value))

    if rounded_value <= 0:
        return "Air-quality toxins", 0.90
    if rounded_value == 1:
        return "LPG / smoke vapors", 0.90
    return "CO / combustion gases", 0.90


def fallback_rule_prediction(readings):
    averages = {
        "mq135": sum(r["mq135"] for r in readings) / len(readings),
        "mq2": sum(r["mq2"] for r in readings) / len(readings),
        "mq7": sum(r["mq7"] for r in readings) / len(readings),
    }

    sensor = max(averages, key=averages.get)
    total = sum(averages.values()) or 1
    label = next(name for name, key in GAS_LABELS if key == sensor)
    confidence = min(0.97, 0.58 + (averages[sensor] / total) * 0.88)

    print("Using fallback rule-based prediction.")

    return label, round(confidence, 3)


def predict_gas(readings):
    try:
        model, feature_scaler, target_scaler = load_ai_model()

        features = build_model_features(readings)

        flat_features = features.reshape(-1, features.shape[-1])
        scaled_flat_features = feature_scaler.transform(flat_features)
        scaled_features = scaled_flat_features.reshape(
            1,
            MODEL_SEQUENCE_LENGTH,
            features.shape[-1],
        )

        raw_prediction = model.predict(scaled_features, verbose=0)

        try:
            decoded_prediction = target_scaler.inverse_transform(raw_prediction)
        except Exception:
            decoded_prediction = raw_prediction

        label, confidence = label_from_prediction(decoded_prediction)

        confidence = max(0.0, min(0.99, float(confidence)))

        print(f"Using trained BiLSTM prediction: {label} ({confidence:.3f})")

        return label, round(confidence, 3)

    except Exception as exc:
        print(f"AI model prediction failed: {exc}")
        return fallback_rule_prediction(readings)


def parse_csv(path):
    with path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = [column for column in REQUIRED_COLUMNS if column not in (reader.fieldnames or [])]

        if missing:
            raise ValueError(f"{path.name} is missing columns: {', '.join(missing)}")

        readings = []

        for raw in reader:
            item = {
                "timestamp": datetime.fromisoformat(raw["timestamp"]).isoformat(),
                "latitude": float(raw["latitude"]),
                "longitude": float(raw["longitude"]),
                "mq135": float(raw["mq135"]),
                "mq2": float(raw["mq2"]),
                "mq7": float(raw["mq7"]),
                "temperature": float(raw["temperature"]),
                "humidity": float(raw["humidity"]),
            }

            item["concentration"] = concentration(item)
            item["risk_level"] = risk_for_concentration(item["concentration"])

            readings.append(item)

    if not readings:
        raise ValueError(f"{path.name} has no readings")

    return readings


def import_mission(path):
    path = Path(path)
    digest = file_hash(path)

    with connect() as conn:
        existing = conn.execute(
            "SELECT id, filename FROM missions WHERE file_hash = ?",
            (digest,),
        ).fetchone()

        if existing:
            return {
                "status": "duplicate",
                "mission_id": existing["id"],
                "filename": existing["filename"],
            }

    readings = parse_csv(path)

    predicted_gas, confidence = predict_gas(readings)

    avg_concentration = sum(r["concentration"] for r in readings) / len(readings)
    max_concentration = max(r["concentration"] for r in readings)
    risk_level = risk_for_concentration(max_concentration)

    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO missions (
                filename, file_hash, started_at, ended_at, reading_count,
                avg_concentration, max_concentration, predicted_gas,
                confidence, risk_level
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                path.name,
                digest,
                readings[0]["timestamp"],
                readings[-1]["timestamp"],
                len(readings),
                avg_concentration,
                max_concentration,
                predicted_gas,
                confidence,
                risk_level,
            ),
        )

        mission_id = cursor.lastrowid

        conn.executemany(
            """
            INSERT INTO readings (
                mission_id, timestamp, latitude, longitude, mq135, mq2, mq7,
                temperature, humidity, concentration, risk_level
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    mission_id,
                    r["timestamp"],
                    r["latitude"],
                    r["longitude"],
                    r["mq135"],
                    r["mq2"],
                    r["mq7"],
                    r["temperature"],
                    r["humidity"],
                    r["concentration"],
                    r["risk_level"],
                )
                for r in readings
            ],
        )

    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    archived = ARCHIVE_DIR / path.name

    if path.parent == INCOMING_DIR:
        shutil.move(str(path), archived)

    return {
        "status": "imported",
        "mission_id": mission_id,
        "filename": path.name,
    }


def import_new_missions():
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)

    results = []

    for path in sorted(INCOMING_DIR.glob("*.csv")):
        try:
            results.append(import_mission(path))
        except Exception as exc:
            results.append(
                {
                    "status": "error",
                    "filename": path.name,
                    "error": str(exc),
                }
            )

    return results