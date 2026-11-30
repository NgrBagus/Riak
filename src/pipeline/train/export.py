import json
import os
from datetime import datetime, timezone

import coremltools as ct
import numpy as np
import torch
from torch import nn

from pipeline.train.features import FEATURES

MODELS_DIR = "models"
MODEL_FILE = "model.mlpackage"   # the same name for every model type
TOLERANCE = 0.001   # metres

LOOKBACK = 24
HORIZON = 24
N_INPUTS = LOOKBACK * len(FEATURES)   # 408 numbers per window for XGBoost


class FlatLinear(nn.Module):
    """Linear Regression as PyTorch: takes (1, 24, 17), flattens it, applies the weights."""
    def __init__(self, coef: np.ndarray, intercept: float):
        super().__init__()
        self.linear = nn.Linear(len(coef), 1)

        # Copy the trained Linear Regression weights into the PyTorch layer
        with torch.no_grad():
            self.linear.weight.copy_(torch.tensor(coef, dtype=torch.float32).reshape(1, -1))
            self.linear.bias.fill_(float(intercept))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # torch.flatten exports cleanly to Core ML; view and reshape with x.shape didn't
        return self.linear(torch.flatten(x, start_dim=1)).squeeze(-1)


class ScaledLSTM(nn.Module):
    """The LSTM with MinMax scaling built in, so the app sends raw values."""
    def __init__(self, lstm: nn.Module, x_min: np.ndarray, x_max: np.ndarray):
        super().__init__()
        self.lstm = lstm

        # Same rule as train_lstm: a feature that never changes gets range 1.0
        x_range = np.where(x_max - x_min == 0, 1.0, x_max - x_min)

        # register_buffer saves these with the model, so they're part of the export
        self.register_buffer("x_min", torch.tensor(x_min, dtype=torch.float32))
        self.register_buffer("x_range", torch.tensor(x_range, dtype=torch.float32))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.lstm((x - self.x_min) / self.x_range)


class Correction(nn.Module):
    """Open-Meteo + learned correction: takes the window and Open-Meteo's forecast."""
    def __init__(self, coef: np.ndarray, intercept: float):
        super().__init__()
        # 18 weights: [Open-Meteo forecast, 17 features of the latest hour]
        self.linear = nn.Linear(len(coef), 1)

        with torch.no_grad():
            self.linear.weight.copy_(torch.tensor(coef, dtype=torch.float32).reshape(1, -1))
            self.linear.bias.fill_(float(intercept))

    def forward(self, x: torch.Tensor, openmeteo: torch.Tensor) -> torch.Tensor:
        # Same order as correction_inputs in model.py
        inputs = torch.cat([openmeteo.unsqueeze(-1), x[:, -1, :]], dim=1)
        return openmeteo + self.linear(inputs).squeeze(-1)


def to_coreml(module: nn.Module, with_openmeteo: bool = False) -> ct.models.MLModel:
    """Convert a PyTorch module that takes one raw (1, 24, 17) window,
    plus Open-Meteo's forecast for the target hour when with_openmeteo is True."""
    module = module.eval()
    examples = [torch.zeros(1, LOOKBACK, len(FEATURES))]
    inputs = [ct.TensorType(name="x", shape=(1, LOOKBACK, len(FEATURES)))]

    if with_openmeteo:
        examples.append(torch.zeros(1))
        inputs.append(ct.TensorType(name="openmeteo", shape=(1,)))

    with torch.no_grad():
        traced = torch.jit.trace(module, tuple(examples))

    return ct.convert(
        traced,
        inputs=inputs,
        outputs=[ct.TensorType(name="wave_height")],
        convert_to="mlprogram",
        # 32-bit math on every device, so the app gets the same numbers as here
        compute_precision=ct.precision.FLOAT32,
        minimum_deployment_target=ct.target.iOS17,
    )

def export_linear(model) -> ct.models.MLModel:
    return to_coreml(FlatLinear(model.coef_, model.intercept_))

def export_lstm(model, scaler: dict) -> ct.models.MLModel:
    return to_coreml(ScaledLSTM(model, scaler["min"], scaler["max"]))

def export_xgboost(model) -> ct.models.MLModel:
    # Early stopping keeps extra trees, but predict() only uses the best ones
    booster = model.get_booster()[: model.best_iteration + 1]
    return ct.converters.xgboost.convert(
        booster,
        mode="regressor",
        feature_names=[f"f{i}" for i in range(N_INPUTS)],
        target="wave_height",
    )

def export_correction(model) -> ct.models.MLModel:
    return to_coreml(Correction(model.coef_, model.intercept_), with_openmeteo=True)

def export_model(name: str, model, scaler: dict | None = None) -> ct.models.MLModel:
    """Export whichever model won."""
    if name == "linear":
        return export_linear(model)
    if name == "correction":
        return export_correction(model)
    if name == "xgboost":
        return export_xgboost(model)
    if name == "lstm":
        return export_lstm(model, scaler)
    raise ValueError(f"unknown model: {name}")


def check_export(mlmodel,
                 name: str,
                 X: np.ndarray,
                 expected: np.ndarray,
                 openmeteo: np.ndarray | None = None) -> float:
    """Return the largest difference between Core ML and the original model, in metres."""
    diffs = []

    for i in range(len(X)):
        if name == "xgboost":
            # XGBoost compares values as 32-bit numbers, so round to 32-bit first.
            # Otherwise a value right at a split point can go the other way.
            inputs = {f"f{k}": float(np.float32(v)) for k, v in enumerate(X[i].ravel())}
        else:
            inputs = {"x": X[i:i+1].astype(np.float32)}

        if name == "correction":
            inputs["openmeteo"] = openmeteo[i:i+1].astype(np.float32)

        out = mlmodel.predict(inputs)["wave_height"]
        pred = float(np.asarray(out).ravel()[0])
        diffs.append(abs(pred - float(expected[i])))

    max_diff = max(diffs)
    print(f"{name}: largest difference over {len(X)} windows = {max_diff:.6f}")
    return max_diff


def feature_info(name: str, trained_at: str) -> dict:
    """Everything the app needs to build the model's input the same way as training."""
    info = {
        "model": name,
        "lookback_hours": LOOKBACK,
        "horizon_hours": HORIZON,
        # Written from FEATURES, never by hand, so the order always matches training
        "features": FEATURES,
        "angles": "sin and cos of the direction in degrees, converted to radians",
        "day_of_year": "2 * pi * ordinal_day / 365.25, using the UTC date",
        "output": "wave_height in metres, 24 hours after the last input hour",
        "trained_at": trained_at,
    }

    if name == "xgboost":
        info["input"] = f"f0..f{N_INPUTS - 1}, one number each"
        info["input_order"] = "f{hour * 17 + feature}, hour 0 = oldest"
        info["input_precision"] = "work out each value as a 32-bit Float, then pass it as a Double"
    else:
        info["input"] = "x"
        info["input_shape"] = [1, LOOKBACK, len(FEATURES)]

    if name == "correction":
        info["input_openmeteo"] = ("openmeteo, shape [1]: Open-Meteo's wave_height forecast "
                                   "for the target hour, in metres")
        info["output"] = "wave_height in metres (Open-Meteo's forecast with the correction added)"

    return info


def write_json(path: str, data: dict) -> None:
    """Write JSON to a temporary file, then move it into place, so a crash can't leave half a file."""
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w") as f:
        # default=float turns any leftover numpy numbers into plain floats
        json.dump(data, f, indent=2, default=float)
    os.replace(tmp_path, path)


def history_line(trained_at: str, metrics: dict) -> dict:
    """A short summary of one run: the winner's scores next to persistence's."""
    best = metrics.get("best")
    val = metrics.get("val", {})
    test = metrics.get("test", {})

    return {
        "trained_at": trained_at,
        "status": metrics.get("status"),
        "best": best,
        "val": val.get(best),
        "val_persistence": val.get("persistence"),
        # Only filled when the run got past the validation check
        "test": test.get(best),
        "test_persistence": test.get("persistence"),
        "test_openmeteo": test.get("openmeteo"),
        "export_max_diff": metrics.get("export_max_diff"),
        "n_windows": metrics.get("n_windows"),
    }


def append_history(line: dict, models_dir: str = MODELS_DIR) -> None:
    """Add one line per run to models/history.jsonl, so you can see the trend over the weeks."""
    os.makedirs(models_dir, exist_ok=True)
    # "a" adds to the end of the file; old lines are never changed
    with open(os.path.join(models_dir, "history.jsonl"), "a") as f:
        f.write(json.dumps(line, default=float) + "\n")


def save_run(name: str | None,
             mlmodel: ct.models.MLModel | None,
             metrics: dict,
             models_dir: str = MODELS_DIR) -> str:
    """Save one training run in models/YYYY-MM-DD/. Returns that folder.

    metrics.json is always saved, even when the model failed a check.
    The model and features.json are only saved when a model is given.
    One summary line is also added to models/history.jsonl.
    """
    now = datetime.now(timezone.utc)
    run_dir = os.path.join(models_dir, now.strftime("%Y-%m-%d"))
    os.makedirs(run_dir, exist_ok=True)

    trained_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    write_json(os.path.join(run_dir, "metrics.json"), {"trained_at": trained_at, **metrics})

    if mlmodel is not None:
        # Every model, including XGBoost's tree model, is saved as .mlpackage
        mlmodel.save(os.path.join(run_dir, MODEL_FILE))
        write_json(os.path.join(run_dir, "features.json"), feature_info(name, trained_at))

    # Every run, passed or failed, gets one line in the history
    append_history(history_line(trained_at, metrics), models_dir)

    return run_dir


def set_current(run_dir: str,
                name: str,
                models_dir: str = MODELS_DIR) -> None:
    """Point models/current.json at a run that passed every check.

    name "openmeteo" means no model beat Open-Meteo's own forecast,
    so the app should show that forecast and there's no model file.
    """
    use_openmeteo = name == "openmeteo"
    write_json(os.path.join(models_dir, "current.json"), {
        "run": os.path.basename(run_dir),
        "model": name,
        "model_file": None if use_openmeteo else os.path.join(run_dir, MODEL_FILE),
        "features_file": None if use_openmeteo else os.path.join(run_dir, "features.json"),
    })
