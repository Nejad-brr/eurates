"""PCA on curve moves, and factor-neutral butterflies.

Empirical fact (Litterman-Scheinkman 1991, still true): 3 principal
components of daily yield-curve changes explain 95%+ of the variance --
level (~all loadings same sign), slope (monotone loadings), curvature
(ends vs belly). This is what makes curve RV tractable: neutralise a
position against PC1 and PC2, and what remains is (mostly) a bet on the
residual you actually want to trade.

Butterfly construction: for tenors (wing1, belly, wing2), fix the belly
weight to 1 and solve the 2x2 linear system that zeroes the exposure to
PC1 and PC2. The resulting fly P&L is driven by curvature and
idiosyncratic cheapness -- the classic mean-reversion RV trade.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class PCAResult:
    loadings: np.ndarray            # (n_tenors, n_components), unit norm
    explained_variance_ratio: np.ndarray
    tenors: np.ndarray


def pca(changes: np.ndarray, tenors, n_components: int = 3) -> PCAResult:
    """PCA of a (n_obs, n_tenors) matrix of yield CHANGES (not levels --
    levels are non-stationary and their PCA is dominated by a spurious
    trend factor)."""
    x = np.asarray(changes, dtype=float)
    x = x - x.mean(axis=0)
    cov = np.cov(x, rowvar=False)
    eigval, eigvec = np.linalg.eigh(cov)
    order = np.argsort(eigval)[::-1]
    eigval, eigvec = eigval[order], eigvec[:, order]
    # sign convention: level factor loads positively
    for k in range(n_components):
        if eigvec[:, k].sum() < 0:
            eigvec[:, k] *= -1
    return PCAResult(
        loadings=eigvec[:, :n_components],
        explained_variance_ratio=eigval[:n_components] / eigval.sum(),
        tenors=np.asarray(tenors, dtype=float),
    )


def butterfly_weights(result: PCAResult, wing1_idx: int, belly_idx: int,
                      wing2_idx: int) -> np.ndarray:
    """Weights (w1, 1, w2) on (wing1, belly, wing2) with zero exposure to
    PC1 (level) and PC2 (slope)."""
    L = result.loadings
    A = np.array([[L[wing1_idx, 0], L[wing2_idx, 0]],
                  [L[wing1_idx, 1], L[wing2_idx, 1]]])
    b = -np.array([L[belly_idx, 0], L[belly_idx, 1]])
    w1, w2 = np.linalg.solve(A, b)
    return np.array([w1, 1.0, w2])
