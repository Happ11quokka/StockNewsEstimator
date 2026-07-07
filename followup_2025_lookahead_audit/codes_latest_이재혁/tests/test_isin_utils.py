from pathlib import Path
import sys

import pandas as pd


CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))


def test_normalize_krx_code_preserves_leading_zero_join_keys():
    from isin_utils import normalize_krx_code

    actual = normalize_krx_code(pd.Series([5930, "005930", " 660 ", pd.NA]))

    assert actual.tolist()[:3] == ["005930", "005930", "000660"]
    assert pd.isna(actual.iloc[3])


def test_final_backtest_scripts_apply_shared_isin_normalization():
    for filename in ("0_nofilter.py", "1_filter.py", "nofilter.py"):
        source = (CODE_DIR / filename).read_text(encoding="utf-8")
        assert "from isin_utils import normalize_krx_code" in source, filename
        assert "normalize_krx_code(" in source, filename
