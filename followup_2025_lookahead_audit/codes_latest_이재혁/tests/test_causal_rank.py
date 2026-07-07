import ast
from pathlib import Path

import numpy as np


FILTER_PATH = Path(__file__).resolve().parents[1] / "1_filter.py"


def _load_causal_rank_function():
    tree = ast.parse(FILTER_PATH.read_text(encoding="utf-8"))
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_causal_percentile_rank"
    )
    namespace = {"np": np}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(FILTER_PATH), "exec"), namespace)
    return namespace["_causal_percentile_rank"]


def test_causal_rank_is_unchanged_when_future_observations_are_appended():
    causal_rank = _load_causal_rank_function()
    history = np.array([3.0, 1.0, 2.0, np.nan, 4.0])
    with_future = np.append(history, [-100.0, 100.0])

    actual = causal_rank(with_future, min_periods=1)[: len(history)]
    expected = causal_rank(history, min_periods=1)

    np.testing.assert_allclose(actual, expected, equal_nan=True)
    np.testing.assert_allclose(expected, [1.0, 0.5, 2 / 3, np.nan, 1.0], equal_nan=True)


def test_final_filter_uses_causal_rank_output():
    source = FILTER_PATH.read_text(encoding="utf-8")

    assert "_causal_percentile_rank(scar_mat[:, n], min_periods=30)" in source
    assert ".rank(axis=0, pct=True)" not in source
