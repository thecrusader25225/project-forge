
import numpy as np

from forge.thematic import (
    ALGORITHM_VERSION,
    _complete_link_clusters,
    _match_old_themes,
)


def test_complete_link_prevents_chaining():
    # A is similar to B, and B to C, but A is not similar to C.
    similarities = np.array([
        [1.0, 0.91, 0.61],
        [0.91, 1.0, 0.90],
        [0.61, 0.90, 1.0],
    ])

    clusters = _complete_link_clusters(
        similarities,
        threshold=0.80,
    )

    assert clusters == [[0, 1], [2]]


def test_complete_link_merges_tight_group():
    similarities = np.array([
        [1.0, 0.91, 0.87],
        [0.91, 1.0, 0.89],
        [0.87, 0.89, 1.0],
    ])

    clusters = _complete_link_clusters(
        similarities,
        threshold=0.85,
    )

    assert clusters == [[0, 1, 2]]


def test_complete_link_keeps_singletons():
    similarities = np.array([
        [1.0, 0.30, 0.20],
        [0.30, 1.0, 0.25],
        [0.20, 0.25, 1.0],
    ])

    clusters = _complete_link_clusters(
        similarities,
        threshold=0.80,
    )

    assert clusters == [[0], [1], [2]]


def test_theme_matching_uses_membership_overlap():
    old = {
        10: {1, 2, 3, 4},
        20: {5, 6, 7},
    }

    new = [
        {1, 2, 3, 4, 8},
        {5, 6, 7, 9},
    ]

    matched = _match_old_themes(
        old,
        new,
        minimum_jaccard=0.50,
    )

    assert matched == {
        0: 10,
        1: 20,
    }


def test_algorithm_version_is_explicit():
    assert ALGORITHM_VERSION == "complete-link-v1"
