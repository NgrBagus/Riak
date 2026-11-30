# Riak — Uluwatu wave forecast

*Riak* is Balinese/Indonesian for the sound of breaking waves.

An end-to-end time-series system for one surf spot, Uluwatu in Bali: a daily data pipeline,
a weekly training pipeline with release gates, and on-device Core ML models for an iOS app.
Every forecast is checked against two baselines before it can reach the app,
and the system falls back to Open-Meteo's own forecast when no model beats it.

![Architecture](docs/architecture.png)

## The honest result

The goal was to predict wave height 24 hours ahead, then to beat (or correct) Open-Meteo's forecast.

Test set: 3,520 hourly windows, July–November 2026, every row scored on the same windows.

| Forecast | MAE (m) | RMSE (m) |
|---|---|---|
| Persistence (wave height now = wave height in 24 h) | 0.273 | 0.358 |
| Linear Regression on the last 24 h | 0.216 | 0.298 |
| XGBoost / LSTM on the last 24 h | 0.211–0.214 (val) | 0.273–0.278 (val) |
| Open-Meteo + learned correction | 0.056 | **0.080** |
| **Open-Meteo forecast** | **0.053** | 0.082 |

**What this shows**

- **The models beat persistence by about 21%**, so they learned real patterns from 24 hours of history.
- **Open-Meteo is about 4× better than any model built from history.** It runs a full ocean model with
  swell arriving from across the Indian Ocean; a model that only sees one point's last 24 hours can't match that.
- **The ground truth is Open-Meteo's own data.** There's no free wave buoy at Uluwatu, so "actual" wave height
  comes from Open-Meteo's model. Open-Meteo is effectively graded against itself, which favours it.
- **Correcting Open-Meteo didn't work yet.** Its past forecasts only go back to 2025-11-17, so the correction
  learned from one wet season. Open-Meteo's average error flips between seasons (+2.8 cm in training,
  −0.4 cm in validation, +2.1 cm in test), so a correction learned in one season is wrong in the next.
  Ridge with 408 inputs made things worse; XGBoost stopped after one tree (nothing to learn).

So the pipeline does what it was built to do: **the correction won on validation, failed the
"beats raw Open-Meteo on test" gate, and the app was pointed at Open-Meteo's forecast instead.**
It retrains every week, so once the data covers a full year of seasons the correction can win on its own.

## How it works

### 1. Ingestion — daily at 09:00 (launchd)

`src/pipeline/ingest.py`

1. **Fetch** hourly data from Open-Meteo's Marine API (10 variables) and Historical Forecast API
   (5 wind variables), in UTC, for the sea grid cell nearest Uluwatu (`cell_selection=sea`).
   Hours later than now are dropped, because the APIs return future hours as forecasts.
2. **Choose the date range**: 730 days on the first run, otherwise from the latest saved hour minus 48 h,
   so a missed day (Mac off, no internet) is caught up on the next run.
3. **Batch checks** reject the whole batch and log why: time zone not UTC, wrong number of hours
   or duplicate hours, missing first or last hour, wrong grid point, or a core column that is empty.
4. **Range checks** keep the batch but set impossible values to null and record them in `quality_flag`.
5. **Upsert** into SQLite with `ON CONFLICT (spot_id, timestamp_utc) DO UPDATE`, so re-fetching is safe.
6. Exit code 1 if any API failed, so the failure is visible in launchd's logs.

### 2. Training — every Sunday at 10:00 (launchd)

`src/pipeline/train/train.py`

1. **Load** marine and weather tables with an inner join on time.
2. **Split by time** 70 / 10 / 20 — never randomly, so the model never sees the future.
3. **Features** (17 per hour): wave, swell, wind-wave and wind values; directions and day of year as sin/cos;
   gaps of 3 hours or less interpolated, longer gaps left empty. The target is copied *before* filling,
   so it's always a real value.
4. **Windows**: 24 hours in → wave height 24 hours after the last input hour. Windows with missing hours are skipped.
5. **Train four models**: Linear Regression, XGBoost (4 settings, early stopping), LSTM (PyTorch, L1 loss,
   early stopping) and an Open-Meteo correction (Ridge on Open-Meteo's forecast + the latest hour).
6. **Pick the best on validation** (MAE, then RMSE).
7. **Release gates** — the winner must pass every one, or the current model stays:

| Gate | If it fails |
|---|---|
| Beats persistence on validation (MAE *and* RMSE) | keep the old model |
| Beats persistence on test | keep the old model |
| Beats raw Open-Meteo on test | the app uses Open-Meteo's forecast |
| Core ML output matches Python within 0.001 m | keep the old model |

8. **Save** `models/YYYY-MM-DD/` (`model.mlpackage`, `features.json`, `metrics.json`) and point
   `models/current.json` at it. Every run, passed or failed, adds a line to `models/history.jsonl`.

### 3. Core ML export

All four model types export to `.mlpackage` and are checked against Python on real test windows:

- **Linear Regression**: weights copied into a PyTorch `nn.Linear`, then converted.
- **LSTM**: the MinMax scaling is built into the model, so the app sends raw values.
- **XGBoost**: only the trees up to the best early-stopping round are exported; inputs are rounded to
  32-bit so split decisions match exactly.
- **Correction**: two inputs, the 24-hour window and Open-Meteo's forecast.

`features.json` records the exact feature order and formulas, so the app builds its input
the same way as training.

## Data

| | |
|---|---|
| Source | [Open-Meteo](https://open-meteo.com) Marine API and Historical Forecast API (free, no key) |
| Location | request point −8.85, 115.05 → marine grid −8.875, 115.042 |
| History | 2024-11-16 onwards, hourly, about 17,800 rows per table |
| Known gap | sea level missing for 264 hours, 2025-01-29 to 2025-02-08 |

## Project layout

```
src/pipeline/
  ingest.py              daily ingestion entry point
  extract/               API settings, fetching, date range, metadata
  transform/quality.py   batch checks and range checks
  load/                  SQLite tables and upsert
  train/
    load.py split.py features.py window.py
    model.py             the four models and predict()
    evaluate.py          MAE, RMSE, pick_best, beats
    export.py            Core ML export, checks, run folders, history
    train.py             weekly training entry point
data/tidal_wave.db       SQLite database (not committed)
models/                  run folders, current.json, history.jsonl
logs/                    ingest.log, train.log, launchd output
```

## Run it

Python 3.13 on macOS.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

```bash
PYTHONPATH=src .venv/bin/python -m pipeline.ingest
```

```bash
PYTHONPATH=src .venv/bin/python -m pipeline.train.train
```

The schedules are two launchd agents in `~/Library/LaunchAgents/`:
`com.tidalwave.ingest` (daily 09:00) and `com.tidalwave.train` (Sunday 10:00).

> On macOS, XGBoost and PyTorch each load their own OpenMP and crash or freeze together.
> `model.py` sets `OMP_NUM_THREADS=1` before either is imported.

## Next steps

- **iOS app**: read `current.json`; show Open-Meteo's forecast, or the model's when one passes every gate.
- **Surf rating**: turn the forecast into what Open-Meteo doesn't give — offshore wind for Uluwatu's
  west-southwest facing reef, southwest swell, long period, and tide.
- **Real ground truth**: log surf sessions in the app, to train on observations instead of model output.
- **Model delivery**: publish the weekly model with a manifest and checksum, and download it in the app.
- **Next project**: Borneo wildfire risk, classifying fire-prone weather with NASA FIRMS satellite
  detections as real labels.
