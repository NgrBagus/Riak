# model.py must be imported first: it sets OMP_NUM_THREADS before PyTorch and XGBoost load
from pipeline.train.model import train_linear, train_xgboost, train_lstm, train_correction, predict

import logging
import os
import sys

import numpy as np

from pipeline.train.evaluate import score, pick_best, beats
from pipeline.train.export import TOLERANCE, export_model, check_export, save_run, set_current
from pipeline.train.features import FEATURES, add_target_copy, add_sin_cos, fill_short_gaps
from pipeline.train.load import load_data
from pipeline.train.split import split_by_time
from pipeline.train.window import make_windows

LOG_DIR = "logs"

log = logging.getLogger("train")


def setup_logging() -> None:
    """Write log messages to the screen and to logs/train.log."""
    os.makedirs(LOG_DIR, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(os.path.join(LOG_DIR, "train.log")),
        ],
    )
    # coremltools logs every conversion step at INFO, so only show its warnings
    logging.getLogger("coremltools").setLevel(logging.WARNING)


def keep_with_forecast(w: dict) -> dict:
    """Keep only windows that have an Open-Meteo forecast for the target hour.

    All four models and Open-Meteo are then scored on exactly the same windows.
    """
    has_forecast = ~np.isnan(w["openmeteo"])
    return {key: values[has_forecast] for key, values in w.items()}


def main() -> None:
    # 1. Load and split
    df = load_data()
    parts = dict(zip(("train", "val", "test"), split_by_time(df)))

    # 2. Features and windows for each split
    windows = {}
    for name, part in parts.items():
        part = add_target_copy(part)
        part = add_sin_cos(part)
        part = fill_short_gaps(part, FEATURES)
        windows[name] = make_windows(part, FEATURES)
        log.info("%s: %d windows", name, len(windows[name]["y"]))

    # Train keeps every window (the correction picks its own).
    # Val and test only keep windows with a forecast, so every score is comparable.
    train = windows["train"]
    val = keep_with_forecast(windows["val"])
    test = keep_with_forecast(windows["test"])
    log.info("with an Open-Meteo forecast: val %d, test %d windows", len(val["y"]), len(test["y"]))

    # Filled in as we go, so a run that stops early still saves what it learned
    metrics = {
        "status": None,
        "n_windows": {"train": len(train["y"]), "val": len(val["y"]), "test": len(test["y"])},
    }

    # 3. Train all four
    linear, linear_val = train_linear(train, val)
    xgb_model, xgb_val = train_xgboost(train, val)
    lstm, lstm_val, scaler = train_lstm(train, val)
    correction, correction_val = train_correction(train, val)

    models = {"linear": linear, "xgboost": xgb_model, "lstm": lstm, "correction": correction}
    val_preds = {"linear": linear_val, "xgboost": xgb_val, "lstm": lstm_val,
                 "correction": correction_val}

    metrics["val"] = {name: score(val["y"], pred) for name, pred in val_preds.items()}
    metrics["val"]["persistence"] = score(val["y"], val["persistence"])
    metrics["val"]["openmeteo"] = score(val["y"], val["openmeteo"])

    # 4. Pick the best on validation
    best = pick_best(val_preds, val["y"])
    metrics["best"] = best
    log.info("best on validation: %s %s", best, metrics["val"][best])

    # 5. Validation check: must beat persistence on both MAE and RMSE
    if not beats(val_preds[best], val["persistence"], val["y"]):
        log.warning("%s does not beat persistence on validation, keeping the current model", best)
        metrics["status"] = "failed_validation"
        save_run(None, None, metrics)
        return

    # 6. Test, once
    test_pred = predict(best, models[best], test["X"], scaler, test["openmeteo"])
    metrics["test"] = {
        best: score(test["y"], test_pred),
        "persistence": score(test["y"], test["persistence"]),
        "openmeteo": score(test["y"], test["openmeteo"]),
    }
    log.info("test: %s %s, persistence %s", best, metrics["test"][best], metrics["test"]["persistence"])

    # 7. Test check
    if not beats(test_pred, test["persistence"], test["y"]):
        log.warning("%s does not beat persistence on test, keeping the current model", best)
        metrics["status"] = "failed_test"
        save_run(None, None, metrics)
        return

    # 8. Must beat Open-Meteo's own forecast on test, or the app shows that forecast instead
    if not beats(test_pred, test["openmeteo"], test["y"]):
        log.warning("%s does not beat raw Open-Meteo on test (%s vs %s), the app will use Open-Meteo",
                    best, metrics["test"][best], metrics["test"]["openmeteo"])
        metrics["status"] = "use_openmeteo"
        run_dir = save_run(None, None, metrics)
        set_current(run_dir, "openmeteo")
        return

    # 9. Export and check that Core ML gives the same answers
    mlmodel = export_model(best, models[best], scaler)

    X_check, om_check = test["X"][:20], test["openmeteo"][:20]
    expected = predict(best, models[best], X_check, scaler, om_check)
    max_diff = check_export(mlmodel, best, X_check, expected, om_check)
    metrics["export_max_diff"] = max_diff

    if max_diff > TOLERANCE:
        log.error("Core ML export differs by %.6f m (over %.6f), keeping the current model", max_diff, TOLERANCE)
        metrics["status"] = "failed_export"
        save_run(None, None, metrics)
        return

    # 10. Save, then point current.json at the new model
    metrics["status"] = "ok"
    run_dir = save_run(best, mlmodel, metrics)
    set_current(run_dir, best)
    log.info("saved %s to %s", best, run_dir)


if __name__ == "__main__":
    setup_logging()
    try:
        main()
    except Exception:
        # Losing to persistence is a normal result (exit 0). A crash is not (exit 1).
        log.exception("training failed")
        sys.exit(1)
