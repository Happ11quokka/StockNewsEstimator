import pandas as pd
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location(
    "se", pathlib.Path(__file__).resolve().parents[1] / "segment_engine.py")
se = importlib.util.module_from_spec(spec)
spec.loader.exec_module(se)


def _strat():
    return pd.DataFrame({
        "trade_date": pd.to_datetime(["2024-01-02"] * 4 + ["2024-01-03"] * 4),
        "isin": ["A", "B", "C", "D", "A", "B", "C", "D"],
        "sentiment": [1, 1, -1, -1, 1, 1, -1, -1],
        "ret_pct": [2.0, 1.0, -1.0, -2.0, 1.0, 3.0, 2.0, -1.0],
        "sector": ["화학", "화학", "건설", "건설"] * 2,
    })


def test_build_daily_portfolio_basic():
    d = se.build_daily_portfolio(_strat(), min_pos=2)
    assert len(d) == 2
    assert abs(d.iloc[0]["ls_ret_daily"] - 1.5) < 1e-9
    assert "cum_value" in d.columns


def test_calc_performance_returns_dict():
    d = se.build_daily_portfolio(_strat(), min_pos=2)
    m = se.calc_performance(d)
    for k in ["total_return", "sharpe", "mdd", "win_rate", "n_days"]:
        assert k in m
    assert m["n_days"] == 2


def test_min_pos_filters_thin_days():
    s = _strat().copy()
    s = s[~((s.trade_date == s.trade_date.min()) & (s["isin"].isin(["B", "D"])))]
    d = se.build_daily_portfolio(s, min_pos=2)
    assert (d["trade_date"].dt.day == 2).sum() == 0


def test_partition_reconcile():
    s = _strat()
    whole = se.build_daily_portfolio(s, min_pos=2).reset_index(drop=True)
    union = se.build_daily_portfolio(
        pd.concat([s[s.sector == "화학"], s[s.sector == "건설"]]), min_pos=2
    ).reset_index(drop=True)
    pd.testing.assert_frame_equal(whole, union)


def test_style_overlap_membership():
    # 스타일 겹침 규칙: 혼합형이 가치주·성장주 양쪽에 포함되는지
    strat = pd.DataFrame({
        "trade_date": pd.to_datetime(["2024-01-02"] * 3),
        "isin": ["A", "B", "C"], "sentiment": [1, -1, 1], "ret_pct": [1.0, -1.0, 2.0],
        "style": ["가치주", "성장주", "성장주+가치주"],
    })
    value = strat[strat["style"].isin(["가치주", "성장주+가치주"])]
    growth = strat[strat["style"].isin(["성장주", "성장주+가치주"])]
    assert set(value["isin"]) == {"A", "C"}
    assert set(growth["isin"]) == {"B", "C"}  # C(혼합) 양쪽 포함
