"""Forecasting methods. Each one: fit(X, y) -> predict P(up) -> explain one row in log-odds contributions."""

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.forecasting.dataset import FEATURE_COLUMNS

# Bump the version whenever features, parameters or targets change: records stay comparable.
# v2: company-filing and open-to-close features. v3: profit/sales/margin/debt features removed (they hurt).
# Records of older forecasts stay as they were.
VERSIONS = {
    "base_rate": "base_rate-v3",  # P(up) = share of up sessions in the training data. The bar to beat.
    "logistic": "logistic-v3",  # statistical baseline: regularised linear model
    "lightgbm": "lightgbm-v3",  # gradient-boosted trees
}


def version(name: str, horizon: str = "1d") -> str:
    """'logistic-v3' for close-to-close, 'logistic-oc-v3' for buy-at-open, sell-at-close."""
    return VERSIONS[name] if horizon == "1d" else VERSIONS[name].replace("-v", f"-{horizon}-v")


def horizon_of(model_version: str) -> str:
    return "oc" if "-oc-" in model_version else "1d"


class Forecaster:
    def __init__(self, name: str, features: list[str] | None = None):
        self.name, self.version = name, VERSIONS[name]
        self.features = features or FEATURE_COLUMNS
        self._p = 0.5
        if name == "logistic":
            self.model = Pipeline([
                ("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
                ("scale", StandardScaler()),
                ("clf", LogisticRegression(C=0.05, max_iter=1000)),
            ])
        elif name == "lightgbm":
            # small, heavily regularised trees: daily returns are mostly noise and overfit easily
            self.model = LGBMClassifier(
                n_estimators=150, learning_rate=0.03, num_leaves=8, min_child_samples=200,
                subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=5.0, verbose=-1, random_state=0,
            )
        else:
            self.model = None

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "Forecaster":
        if self.model is None or y.nunique() < 2:
            self.model, self._p = None, float(y.mean()) if len(y) else 0.5
        else:
            self.model.fit(X[self.features], y.astype(int))
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        if self.model is None:
            return np.full(len(X), self._p)
        return self.model.predict_proba(X[self.features])[:, 1]

    def explain(self, X: pd.DataFrame) -> list[dict[str, float]]:
        """Per-row contribution of each feature to the log-odds of 'up' (positive = pushes towards up)."""
        if self.model is None:
            return [{} for _ in range(len(X))]
        if self.name == "lightgbm":
            contrib = self.model.predict_proba(X[self.features], pred_contrib=True)[:, :-1]  # last col = bias
        else:
            scaled = self.model[:-1].transform(X[self.features])
            contrib = scaled * self.model[-1].coef_[0]
        return [dict(zip(self.features, map(float, row))) for row in contrib]
