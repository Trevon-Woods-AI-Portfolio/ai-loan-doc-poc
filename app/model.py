"""A small local ML model for operational follow-up priority, never credit decisions."""
import json
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, average_precision_score, confusion_matrix,
                             precision_score, recall_score, roc_auc_score, f1_score)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

FEATURES = ['stage_age_hours', 'hours_to_closing', 'missing_doc_count',
            'external_wait', 'unresolved_conditions', 'prior_followups']

def generate(n=4000, seed=4373):
    """No real records. A stochastic scenario generator creates a teaching target.

    Target: an unresolved operational follow-up at the next synthetic checkpoint.
    These relationships are assumptions, not evidence about real borrowers.
    """
    r = np.random.default_rng(seed)
    x = np.column_stack([r.uniform(0, 240, n), r.uniform(12, 720, n),
        r.integers(0, 5, n), r.integers(0, 2, n), r.integers(0, 5, n),
        r.integers(0, 5, n)]).astype(float)
    z = -3.0 + x[:,0]/75 - x[:,1]/300 + x[:,2]*.6 + x[:,3]*.8 + x[:,4]*.45 + x[:,5]*.15
    y = r.binomial(1, 1/(1+np.exp(-z)))
    return x, y

def train():
    x, y = generate()
    # Split first. Scaling is fitted only inside the training pipeline.
    tr, te = train_test_split(np.arange(len(y)), test_size=.25, random_state=42, stratify=y)
    m = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500, random_state=42))
    m.fit(x[tr], y[tr])
    p = m.predict_proba(x[te])[:,1]
    pred = p >= .5
    rule = (x[te,0] >= 72).astype(int)
    metrics = dict(training_records=len(tr), test_records=len(te), seed=4373,
        split_seed=42, threshold=.5, positive_test_records=int(y[te].sum()),
        accuracy=float(accuracy_score(y[te], pred)), precision=float(precision_score(y[te], pred)),
        recall=float(recall_score(y[te], pred)), f1=float(f1_score(y[te], pred)),
        roc_auc=float(roc_auc_score(y[te], p)), average_precision=float(average_precision_score(y[te], p)),
        confusion_matrix=confusion_matrix(y[te], pred).tolist(),
        baseline_f1=float(f1_score(y[te], rule)),
        baseline_accuracy=float(accuracy_score(y[te], rule)),
        baseline_roc_auc=float(roc_auc_score(y[te], x[te,0])),
        caveat='Held-out synthetic scenarios from one generator. No production or fair-lending validation.',
        features=FEATURES)
    return m, metrics

class PriorityModel:
    def __init__(self):
        self.pipeline, self.metrics = train()

    def score(self, features):
        x = np.array([[features[k] for k in FEATURES]], dtype=float)
        p = float(self.pipeline.predict_proba(x)[0,1])
        # Contributions describe this model's score, not causal delay drivers.
        scaled = self.pipeline[0].transform(x)[0]
        c = scaled * self.pipeline[1].coef_[0]
        reasons = [{'feature': FEATURES[i], 'value': float(x[0,i]),
                    'contribution': round(float(c[i]), 3)}
                   for i in np.argsort(-c)[:3]]
        return round(p*100, 1), reasons

if __name__ == '__main__':
    _, metrics = train()
    root = Path(__file__).resolve().parents[1]
    (root/'artifacts').mkdir(exist_ok=True)
    (root/'artifacts/model_metrics.json').write_text(json.dumps(metrics, indent=2))
    print(json.dumps(metrics, indent=2))
