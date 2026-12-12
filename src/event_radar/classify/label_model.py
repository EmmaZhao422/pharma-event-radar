"""Combine labeling-function votes into probabilistic labels.

Two combiners:

* :func:`majority_vote` — unweighted plurality.
* :class:`LabelModel` — a generative model in the spirit of Snorkel / Dawid-Skene with
  one accuracy parameter per LF, fitted by EM without ground truth:

      P(lambda_j = y | Y = y)      = a_j
      P(lambda_j = k != y | Y = y) = (1 - a_j) / (K - 1)
      abstentions are independent of Y

  LFs are assumed conditionally independent given the true class. The accuracies get
  a Beta prior (mean 0.75) so that rarely firing LFs stay near the prior. The class
  prior is uniform by default: how often rules fire for a class says little about how
  common the class is, and a learned prior would veto single votes for rare but
  important classes (a deal, a rejection).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

ABSTAIN = -1


def majority_vote(L: np.ndarray, n_classes: int) -> np.ndarray:
    """Row-normalized vote shares; rows with no votes are all-zero."""
    n = L.shape[0]
    probs = np.zeros((n, n_classes))
    for k in range(n_classes):
        probs[:, k] = np.sum(k == L, axis=1)
    tot = probs.sum(axis=1, keepdims=True)
    return np.divide(probs, tot, out=np.zeros_like(probs), where=tot > 0)


@dataclass
class LabelModel:
    n_classes: int
    prior_accuracy: float = 0.75
    prior_strength: float = 10.0
    learn_class_prior: bool = False
    max_iter: int = 200
    tol: float = 1e-6
    accuracies: np.ndarray = field(default_factory=lambda: np.empty(0))
    class_prior: np.ndarray = field(default_factory=lambda: np.empty(0))
    n_iter_: int = 0

    def fit(self, L: np.ndarray) -> LabelModel:
        m = L.shape[1]
        self.accuracies = np.full(m, self.prior_accuracy)
        self.class_prior = np.full(self.n_classes, 1.0 / self.n_classes)
        covered = (L != ABSTAIN).any(axis=1)
        Lc = L[covered]
        if Lc.shape[0] == 0:
            return self
        for it in range(self.max_iter):
            post = self._posterior(Lc)
            # M-step: expected number of correct votes per LF
            new_acc = np.empty(m)
            for j in range(m):
                fired = Lc[:, j] != ABSTAIN
                n_j = fired.sum()
                correct = post[fired, Lc[fired, j]].sum() if n_j else 0.0
                a0 = self.prior_accuracy * self.prior_strength
                new_acc[j] = (correct + a0) / (n_j + self.prior_strength)
            new_acc = np.clip(new_acc, 1.0 / self.n_classes + 1e-3, 0.995)
            if self.learn_class_prior:
                new_prior = (post.sum(axis=0) + 1.0) / (post.shape[0] + self.n_classes)
            else:
                new_prior = self.class_prior
            delta = max(np.abs(new_acc - self.accuracies).max(), np.abs(new_prior - self.class_prior).max())
            self.accuracies, self.class_prior = new_acc, new_prior
            self.n_iter_ = it + 1
            if delta < self.tol:
                break
        return self

    def _posterior(self, L: np.ndarray) -> np.ndarray:
        n, m = L.shape
        K = self.n_classes
        logp = np.tile(np.log(self.class_prior), (n, 1))
        log_a = np.log(self.accuracies)
        log_na = np.log((1 - self.accuracies) / (K - 1))
        for j in range(m):
            fired = L[:, j] != ABSTAIN
            if not fired.any():
                continue
            contrib = np.full((int(fired.sum()), K), log_na[j])
            contrib[np.arange(contrib.shape[0]), L[fired, j]] = log_a[j]
            logp[fired] += contrib
        logp -= logp.max(axis=1, keepdims=True)
        p = np.exp(logp)
        return p / p.sum(axis=1, keepdims=True)

    def predict_proba(self, L: np.ndarray) -> np.ndarray:
        """Posterior class probabilities; rows with no LF votes are all-zero (unlabeled)."""
        probs = np.zeros((L.shape[0], self.n_classes))
        covered = (L != ABSTAIN).any(axis=1)
        if covered.any():
            probs[covered] = self._posterior(L[covered])
        return probs
