import pandas as pd
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location(
    "bsm", pathlib.Path(__file__).resolve().parents[1] / "build_segment_map.py")
bsm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bsm)


def test_normalize_text():
    assert bsm.normalize_text("㈜현대차 ") == "현대차"
    assert bsm.normalize_text("(주)NHN") == "NHN"


def test_size_to_2level():
    assert bsm.size_to_2level("대형주") == "대형주"
    assert bsm.size_to_2level("중형주") == "중소형"
    assert bsm.size_to_2level("소형주") == "중소형"
    assert bsm.size_to_2level("중소형") == "중소형"


def test_mode_label_picks_most_frequent():
    s = pd.Series(["화학", "화학", "건설"])
    assert bsm.mode_label(s) == "화학"
