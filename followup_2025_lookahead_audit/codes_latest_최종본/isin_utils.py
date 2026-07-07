"""ISIN/KRX stock-code normalization shared by the final backtests."""

import pandas as pd


def normalize_krx_code(values: pd.Series) -> pd.Series:
    """Return nullable string join keys padded to the six-digit KRX code width."""
    normalized = values.astype("string").str.strip()
    normalized = normalized.str.replace(r"^(\d+)\.0+$", r"\1", regex=True)
    return normalized.str.zfill(6)
