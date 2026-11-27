# AI Drone Gas Detection Dashboard

A web dashboard for importing, storing, exploring, and visualizing gas-sensor readings collected by drone missions. The project is designed as a demonstration using generated CSV data, with a workflow that can accept real mission CSVs later.

## Features

- Import mission CSVs through the dashboard or scan the backend's incoming-missions folder.
- Validate the expected CSV columns and prevent duplicate imports using a SHA-256 file hash.
- Store mission summaries and individual readings in SQLite; new missions append to historical data.
- View combined history or filter to an individual mission.
- Review mission counts, reading counts, latest mission time, and risk status.
- Explore gas, temperature, humidity, and mission comparison charts.
- Filter readings by time period and choose individual MQ sensor traces.
- Plot sensor coordinates and a concentration heat layer on a Leaflet map.
- Display a gas-category prediction and confidence in the prediction panel.

```text
gas-drone-dashboard/
├── backend/
│   ├── app.py
│   ├── config.py
│   ├── db.py
│   ├── importer.py
│   ├── sample_data.py
│   ├── requirements.txt
│   ├── models/                 # model and scaler files, when supplied
│   └── data/
│       ├── incoming_missions/  # CSV import drop folder
│       ├── imported_missions/  # archived source CSVs
│       └── missions.db         # SQLite database
└── frontend/
    ├── src/
    │   ├── main.jsx
    │   └── styles.css
    ├── package.json
    └── index.html
```

## Mission CSV Format

The CSV must include these headers. Column order does not matter, but the header names must match:

```csv
timestamp,latitude,longitude,mq135,mq2,mq7,temperature,humidity
2026-06-24T10:30:00,12.971600,77.594600,180.5,240.2,135.9,28.4,62.1
```

Use ISO-formatted timestamps and numeric values without units in cells. For example, use `240.2`, not `240.2 ppm`.

## Setup

### Backend

From the `backend` directory, create and activate a virtual environment, then install requirements:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Start Flask:

```powershell
python app.py
```

The API runs at `http://127.0.0.1:5000`.

### Frontend

In a second terminal, from the `frontend` directory:

```powershell
npm install
npm run dev
```

Open the Vite URL printed in the terminal, usually `http://127.0.0.1:5173`.

The frontend expects the backend at `http://127.0.0.1:5000/api` by default. Set `VITE_API_URL` in a frontend `.env` file to use a different API base URL.

## Importing Data

1. Upload a `.csv` file through the dashboard, or copy it into `backend/data/incoming_missions/`.
2. For a folder import, use the dashboard's scan control.
3. The backend validates and parses the readings, checks the file hash, and appends a mission and its readings to SQLite.
4. Successfully imported incoming files are moved to `backend/data/imported_missions/`.

The same CSV content is recognized as a duplicate by its SHA-256 hash. A duplicate is skipped rather than inserted again.

## API Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Backend health check |
| `GET` | `/api/overview` | Dashboard summary statistics |
| `GET` | `/api/missions` | List imported missions |
| `GET` | `/api/readings` | Readings, optionally filtered by mission |
| `GET` | `/api/charts` | Chart and mission comparison data |
| `GET` | `/api/prediction` | Prediction for latest or selected mission |
| `POST` | `/api/import/upload` | Upload and import one CSV (`file` form field) |
| `POST` | `/api/import/scan` | Scan and import CSVs from the incoming folder |

## Prediction Model

The prediction integration belongs to `backend/importer.py`. The deployment needs a model and the matching preprocessing scalers under `backend/models/`; the expected filenames in the current implementation are:

```text
backend/models/tuned_bilstm.keras
backend/models/feature_scaler.pkl
backend/models/target_scaler.pkl
```

Model input shape, feature order, sequence length, target encoding, and scaler behavior must match the training pipeline. The current importer contains a rule-based fallback if model loading or inference fails. Check the backend terminal logs when importing a new mission to determine which path produced its prediction. Predictions are stored with the mission at import time, so importing a new mission is needed to generate a fresh saved prediction. Existing database rows keep their previously saved prediction unless deliberately recomputed.

The prediction panel's explanatory text is frontend content; it should accurately describe the actual backend prediction mode configured for the project.

## Risk Levels

The current backend uses concentration thresholds:

| Maximum reading concentration | Risk |
| --- | --- |
| Below 380 | Safe |
| 380 to below 620 | Warning |
| 620 or higher | Danger |

These are demonstration thresholds and should be calibrated against the sensor specifications, units, and applicable safety guidance before operational use.

## Data Notes

- The sample-data generator is intended for demonstrations and testing; generated readings are synthetic.
- The concentration field is currently derived as the maximum of `mq135`, `mq2`, and `mq7` for each reading.
- CSV values must be numeric and complete for the parser as currently implemented. Missing or malformed values can cause that file's import to fail.
- SQLite stores mission metadata separately from timestamped readings, linked by `mission_id`.

## Future Work

- Confirm and document the trained model's exact feature/sequence/target contract.
- Add explicit missing-value and sensor-quality handling.
- Recompute predictions for historical missions when desired.
- Add calibrated thresholds, alerting, and report export.
- Connect the incoming folder to the actual SD-card workflow.