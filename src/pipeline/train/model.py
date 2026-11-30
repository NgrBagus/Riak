import os

# XGBoost and PyTorch each bring their own OpenMP, and using both can crash or freeze on macOS.
# One thread each avoids the clash. This must run before either library is imported.
os.environ.setdefault("OMP_NUM_THREADS", "1")

import copy

import numpy as np
import torch
import xgboost as xgb
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.metrics import mean_absolute_error
from torch import nn
from torch.utils.data import DataLoader, TensorDataset


def flatten(X: np.ndarray) -> np.ndarray:
    # (n, 24, 17) -> (n, 408)
    return X.reshape(len(X), -1)


def train_linear(train: dict, val: dict) -> tuple[LinearRegression, np.ndarray]:
    model = LinearRegression()
    model.fit(flatten(train["X"]), train["y"])

    val_pred = model.predict(flatten(val["X"]))
    print(f"Linear: val MAE {mean_absolute_error(val['y'], val_pred):.4f}")
    return model, val_pred


def train_xgboost(train: dict, val: dict) -> tuple[xgb.XGBRegressor, np.ndarray]:
    X_train, X_val = flatten(train["X"]), flatten(val["X"])

    best_model, best_pred, best_mae = None, None, float("inf")

    for max_depth in (3, 5):
        for learning_rate in (0.05, 0.1):
            model = xgb.XGBRegressor(
                max_depth=max_depth,
                learning_rate=learning_rate,
                n_estimators=1000,
                early_stopping_rounds=50,
                eval_metric="mae",
                base_score=0.5,
            )
            model.fit(X_train, train["y"], eval_set=[(X_val, val["y"])], verbose=False)

            val_pred = model.predict(X_val)
            mae = mean_absolute_error(val["y"], val_pred)
            print(f"XGBoost depth={max_depth} lr={learning_rate}: "
                  f"val MAE {mae:.4f} ({model.best_iteration + 1} trees)")

            if mae < best_mae:
                best_model, best_pred, best_mae = model, val_pred, mae

    return best_model, best_pred


class WaveLSTM(nn.Module):
    def __init__(self, n_features: int, hidden_size: int):
        super().__init__()
        self.lstm = nn.LSTM(n_features, hidden_size, batch_first=True)
        self.head = nn.Linear(hidden_size, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out, _ = self.lstm(x)                         # (batch, 24, hidden)
        return self.head(out[:, -1, :]).squeeze(-1)  # last hour -> (batch,)


def train_lstm(train: dict, val: dict) -> tuple[nn.Module, np.ndarray, dict]:
    torch.manual_seed(42)

    # MinMax scaler, fit on train X only (one min/max per feature)
    n_features = train["X"].shape[2]
    x_min = train["X"].reshape(-1, n_features).min(axis=0)
    x_max = train["X"].reshape(-1, n_features).max(axis=0)
    x_range = np.where(x_max - x_min == 0, 1.0, x_max - x_min)

    def scale(X: np.ndarray) -> torch.Tensor:
        return torch.tensor((X - x_min) / x_range, dtype=torch.float32)

    X_train, X_val = scale(train["X"]), scale(val["X"])
    y_train = torch.tensor(train["y"], dtype=torch.float32)

    loader = DataLoader(TensorDataset(X_train, y_train), batch_size=128, shuffle=True)
    loss_fn = nn.L1Loss()

    best_model, best_pred, best_mae = None, None, float("inf")

    for hidden_size in (32, 64):
        model = WaveLSTM(n_features, hidden_size)
        optimizer = torch.optim.Adam(model.parameters(), lr=0.001)

        best_state, best_epoch_mae, best_epoch, bad_epochs = None, float("inf"), 0, 0

        for epoch in range(1, 51):
            model.train()
            for xb, yb in loader:
                optimizer.zero_grad()
                loss = loss_fn(model(xb), yb)
                loss.backward()
                optimizer.step()

            model.eval()
            with torch.no_grad():
                val_pred = model(X_val).numpy()
            mae = mean_absolute_error(val["y"], val_pred)

            if mae < best_epoch_mae:
                best_state = copy.deepcopy(model.state_dict())
                best_epoch_mae, best_epoch, bad_epochs = mae, epoch, 0
            else:
                bad_epochs += 1
                if bad_epochs >= 5:
                    break

        # Go back to the best epoch for this hidden size
        model.load_state_dict(best_state)
        model.eval()
        with torch.no_grad():
            val_pred = model(X_val).numpy()

        print(f"LSTM hidden={hidden_size}: val MAE {best_epoch_mae:.4f} (best epoch {best_epoch})")

        if best_epoch_mae < best_mae:
            best_model, best_pred, best_mae = model, val_pred, best_epoch_mae

    scaler = {"min": x_min, "max": x_max}
    return best_model, best_pred, scaler


def correction_inputs(X: np.ndarray, openmeteo: np.ndarray) -> np.ndarray:
    """Open-Meteo's forecast + the 17 features of the latest hour -> (n, 18).

    Only the latest hour, not all 24: with one season of data,
    408 inputs overfit and made the correction worse.
    """
    return np.column_stack([openmeteo, X[:, -1, :]])


def train_correction(train: dict, val: dict) -> tuple[Ridge, np.ndarray]:
    """Learn Open-Meteo's mistake: predict (actual - Open-Meteo), then add it back.

    Open-Meteo's past forecasts only start on 2025-11-17, so training uses
    the windows that have one. val must only hold windows with a forecast.
    """
    has_forecast = ~np.isnan(train["openmeteo"])
    om_train = train["openmeteo"][has_forecast]

    X_train = correction_inputs(train["X"][has_forecast], om_train)
    error_train = train["y"][has_forecast] - om_train   # what Open-Meteo got wrong
    X_val = correction_inputs(val["X"], val["openmeteo"])

    best_model, best_pred, best_mae = None, None, float("inf")

    # Ridge keeps the corrections small; a bigger alpha means a smaller correction
    for alpha in (1.0, 10.0, 100.0, 1000.0):
        model = Ridge(alpha=alpha)
        model.fit(X_train, error_train)

        val_pred = val["openmeteo"] + model.predict(X_val)
        mae = mean_absolute_error(val["y"], val_pred)
        print(f"Correction alpha={alpha}: val MAE {mae:.4f} ({len(error_train)} training windows)")

        if mae < best_mae:
            best_model, best_pred, best_mae = model, val_pred, mae

    return best_model, best_pred


def predict(name: str,
            model,
            X: np.ndarray,
            scaler: dict | None = None,
            openmeteo: np.ndarray | None = None) -> np.ndarray:
    """Predict with any of the four models, preparing X the way that model was trained."""
    # Linear Regression and XGBoost were trained on flat rows of 408 values
    if name in ("linear", "xgboost"):
        return model.predict(flatten(X))

    # The correction adds its learned error on top of Open-Meteo's forecast
    if name == "correction":
        return openmeteo + model.predict(correction_inputs(X, openmeteo))

    # The LSTM was trained on scaled data, so scale with the TRAINING min and max.
    # This must match scale() inside train_lstm exactly.
    if name == "lstm":
        x_range = np.where(scaler["max"] - scaler["min"] == 0, 1.0, scaler["max"] - scaler["min"])
        X_scaled = torch.tensor((X - scaler["min"]) / x_range, dtype=torch.float32)

        model.eval()
        with torch.no_grad():
            return model(X_scaled).numpy()

    raise ValueError(f"unknown model: {name}")