import json
from pathlib import Path
from typing import Dict, Tuple

import pandas as pd
import pytest


def load_mt5_snapshot() -> Tuple[Dict[str, object], Dict[str, pd.DataFrame]]:
    fixture_dir = Path(__file__).resolve().parent / "fixtures" / "mt5"
    meta_path = fixture_dir / "snapshot.json"

    if not meta_path.exists():
        pytest.skip("MT5 snapshot not found. Run scripts/capture_mt5_snapshot.py.")

    with open(meta_path, "r", encoding="utf-8") as handle:
        meta = json.load(handle)

    frames: Dict[str, pd.DataFrame] = {}
    files = meta.get("files", {})
    for key, filename in files.items():
        path = fixture_dir / filename
        if not path.exists():
            pytest.skip(f"MT5 snapshot file missing: {path}")
        df = pd.read_csv(path)
        if "time" in df.columns:
            df["time"] = pd.to_datetime(df["time"], errors="coerce", utc=True)
        frames[key] = df

    return meta, frames
