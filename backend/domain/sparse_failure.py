"""Select retained accessibility indicators with L1-penalized logistic regression."""
from hashlib import sha256
import json

from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from core.errors import DomainError
from domain.trial_metrics import METRICS, vector


def analyze(trial, history):
    failed = [not row["understood"] for row in history]
    if len(history) < 24 or min(sum(failed), len(history) - sum(failed)) < 5:
        raise DomainError(409, "Voice history needs 24 comparable trials and five examples of each outcome")
    samples = [vector(row) for row in history]
    scaler = StandardScaler().fit(samples)
    model = LogisticRegression(solver="liblinear", penalty="l1", C=.35, random_state=31)
    model.fit(scaler.transform(samples), failed)
    probability = float(model.predict_proba(scaler.transform([vector(trial)]))[0][1])
    retained = [
        {"metric": name, "standardized_weight": round(float(score), 4)}
        for name, score in zip(METRICS, model.coef_[0], strict=True)
        if abs(score) >= 1e-4
    ]
    digest = sha256(json.dumps(history, sort_keys=True).encode()).hexdigest()
    return {
        "risk": round(probability, 5), "retained_metrics": retained,
        "locale": trial["locale"], "training_rows": len(history), "source_sha256": digest,
    }
