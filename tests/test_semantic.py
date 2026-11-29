
from forge.semantic import cosine_similarity


def test_cosine_identical_vectors():
    assert cosine_similarity(
        [1.0, 0.0],
        [1.0, 0.0],
    ) == 1.0


def test_cosine_orthogonal_vectors():
    assert cosine_similarity(
        [1.0, 0.0],
        [0.0, 1.0],
    ) == 0.0


def test_cosine_handles_zero_vectors():
    assert cosine_similarity(
        [0.0, 0.0],
        [1.0, 0.0],
    ) == 0.0


def test_cosine_rejects_dimension_mismatch():
    assert cosine_similarity(
        [1.0],
        [1.0, 0.0],
    ) == 0.0
