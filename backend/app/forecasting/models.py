"""Forecasting methods. Each one: fit(X, y) -> predict P(up) -> explain one row in log-odds contributions."""

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.forecasting.dataset import FEATURE_COLUMNS

# Bump the version whenever features, parameters or targets change: records stay comparable.
# v2: company-filing and open-to-close features. v3: profit/sales/margin/debt features removed (they hurt).
# v4: random forest, ensemble, 5-day swing forecasts (inputs as v3).
# v5: learns from the last 5 years instead of everything since 2008; new calm/wild (mv) forecasts.
# Records of older forecasts stay as they were.
VERSIONS = {
    "base_rate": "base_rate-v5",  # P(up) = share of up sessions in the training data. The bar to beat.
    "logistic": "logistic-v5",  # statistical baseline: regularised linear model
    "lightgbm": "lightgbm-v5",  # gradient-boosted trees
    "random_forest": "random_forest-v5",  # sanity check: if boosted trees can't beat it, they are overfit
    "ensemble": "ensemble-v5",  # the three above, weighted by how well each did over the last quarter
}
PARTS = ["logistic", "lightgbm", "random_forest"]
METHODS = {"mv": ["base_rate", "lightgbm"], "mvo": ["base_rate", "lightgbm"]}  # forecast types that don't use every method
RECENT = 63  # sessions (about a quarter) used to weight the ensemble's parts


def version(name: str, horizon: str = "1d") -> str:
    """'logistic-v5' for close-to-close, 'logistic-oc-v5' for buy-at-open, sell-at-close, 'logistic-5d-v5' swing."""
    return VERSIONS[name] if horizon == "1d" else VERSIONS[name].replace("-v", f"-{horizon}-v")


def horizon_of(model_version: str) -> str:
    return next((h for h in ("oc", "5d", "mv", "mvo") if f"-{h}-" in model_version), "1d")


class Forecaster:
    def __init__(self, name: str, features: list[str] | None = None, sessions: int = 1):
        """sessions: how many sessions until a label is known (5 for swing): the ensemble's check skips that gap."""
        self.name, self.version, self.sessions = name, VERSIONS[name], sessions
        self.features = features or FEATURE_COLUMNS
        self._p = 0.5
        self.weights: dict[str, float] = {}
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
        elif name == "random_forest":
            self.model = Pipeline([
                ("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
                ("clf", RandomForestClassifier(n_estimators=60, max_depth=6, min_samples_leaf=200, max_features=0.3,
                                               max_samples=0.25, n_jobs=-1, random_state=0)),
            ])
        else:
            self.model = None
        self.parts: dict[str, Forecaster] = {}

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "Forecaster":
        if self.name == "ensemble":
            return self._fit_ensemble(X, y)
        if self.model is None or y.nunique() < 2:
            self.model, self._p = None, float(y.mean()) if len(y) else 0.5
        else:
            self.model.fit(X[self.features], y.astype(int))
        return self

    def _fit_ensemble(self, X: pd.DataFrame, y: pd.Series) -> "Forecaster":
        """Weights from each part's skill over the newest RECENT sessions, scored by copies trained only on
        older rows (with the label gap left out), so the weights are out-of-sample. Then refit on everything."""
        dates = np.sort(X["date"].unique()) if "date" in X else []
        skill = dict.fromkeys(PARTS, 0.0)
        if len(dates) > 4 * RECENT:
            val = (X["date"] >= dates[-RECENT]).to_numpy()
            old = (X["date"] < dates[-RECENT - self.sessions + 1]).to_numpy()
            yv = y[val].to_numpy()
            base = float(np.mean((y[old].mean() - yv) ** 2))
            for n in PARTS:
                p = Forecaster(n, self.features).fit(X[old], y[old]).predict(X[val])
                skill[n] = base - float(np.mean((p - yv) ** 2))
        pos = {n: max(s, 0.0) for n, s in skill.items()}
        total = sum(pos.values())
        # nobody beat the plain base rate lately: no reason to favour one part, so weigh them equally
        self.weights = {n: round(v / total if total > 0 else 1 / len(PARTS), 4) for n, v in pos.items()}
        self.parts = {n: Forecaster(n, self.features).fit(X, y) for n in PARTS}
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        if self.name == "ensemble":
            return sum(w * self.parts[n].predict(X) for n, w in self.weights.items())
        if self.model is None:
            return np.full(len(X), self._p)
        return self.model.predict_proba(X[self.features])[:, 1]

    def explain(self, X: pd.DataFrame) -> list[dict[str, float]]:
        """Per-row contribution of each feature to the log-odds of 'up' (positive = pushes towards up)."""
        if self.name == "ensemble":  # weighted mix of the parts that can explain themselves (not the forest)
            parts = {n: self.parts[n].explain(X) for n in ("logistic", "lightgbm")}
            w = {n: self.weights[n] for n in parts}
            total = sum(w.values()) or 1.0
            return [{k: sum(w[n] * parts[n][i].get(k, 0.0) for n in parts) / total for k in self.features}
                    for i in range(len(X))]
        if self.model is None or self.name == "random_forest":
            return [{} for _ in range(len(X))]
        if self.name == "lightgbm":
            contrib = self.model.predict_proba(X[self.features], pred_contrib=True)[:, :-1]  # last col = bias
        else:
            scaled = self.model[:-1].transform(X[self.features])
            contrib = scaled * self.model[-1].coef_[0]
        return [dict(zip(self.features, map(float, row))) for row in contrib]
