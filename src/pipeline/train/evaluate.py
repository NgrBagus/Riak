import numpy as np


def mae(y: np.ndarray, pred: np.ndarray) -> float:
    """Mean absolute error, in metres."""
    # float() turns numpy numbers into plain floats, so they always save to JSON
    return float(np.mean(np.abs(y - pred)))

def rmse(y: np.ndarray, pred: np.ndarray) -> float:
    """Root mean squared error, in metres. Big misses count more than in MAE."""
    return float(np.sqrt(np.mean((y - pred) ** 2)))

def score(y: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    return {"mae": mae(y, pred), "rmse": rmse(y, pred)}

def pick_best(val_preds: dict[str, np.ndarray],
              y_val: np.ndarray) -> str:
    """Lowest validation MAE wins. RMSE only breaks a tie."""
    scores = {}
    for name, preds in val_preds.items():

        model_mae = mae(y_val, preds)
        model_rmse = rmse(y_val, preds)
        scores[name] = (model_mae, model_rmse)

        print(f"{name:>8}: MAE {model_mae:.4f}  RMSE {model_rmse:.4f}")

    # Tuples compare in order: MAE first, then RMSE
    best = min(scores, key=scores.get)
    print(f"Best: {best}")
    return best

def beats(model_pred: np.ndarray,
          baseline_pred: np.ndarray,
          y: np.ndarray) -> bool:
    """True only if the model's MAE and RMSE are both strictly lower than the baseline's."""
    model_mae = mae(y, model_pred)
    model_rmse = rmse(y, model_pred)

    baseline_mae = mae(y, baseline_pred)
    baseline_rmse = rmse(y, baseline_pred)

    return model_mae < baseline_mae and model_rmse < baseline_rmse

def compare_with_openmeteo(y: np.ndarray,
                           model_pred: np.ndarray,
                           persistence: np.ndarray,
                           openmeteo: np.ndarray) -> dict:
    """Score the model, persistence and Open-Meteo on the same windows. For the report only."""
    # Keep only windows where openmeteo isn't NaN
    mask = ~np.isnan(openmeteo)
    n_windows = int(mask.sum())

    if n_windows == 0:
        return {"n_windows": 0, "model": None, "persistence": None, "openmeteo": None}

    # Score all three on those same windows
    result = {"n_windows": n_windows}

    for name, pred in [("model", model_pred),
                       ("persistence", persistence),
                       ("openmeteo", openmeteo)]:

        y_kept, pred_kept = y[mask], pred[mask]
        result[name] = score(y_kept, pred_kept)

    return result
