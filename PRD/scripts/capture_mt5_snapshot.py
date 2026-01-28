import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from config import TradingMode, get_timeframes
from data_fetcher import fetch_ohlc, SUPPORTED_SYMBOLS


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Capture MT5 OHLC snapshots for tests.")
    parser.add_argument(
        "--mode",
        choices=[mode.value for mode in TradingMode],
        default=TradingMode.INTRADAY.value,
        help="Trading mode to select timeframes.",
    )
    parser.add_argument(
        "--bars",
        type=int,
        default=500,
        help="Number of bars per timeframe to fetch.",
    )
    parser.add_argument(
        "--output-dir",
        default="fixtures/mt5",
        help="Directory to write snapshot CSVs and metadata.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    mode = TradingMode(args.mode)
    timeframes = get_timeframes(mode)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    for symbol in SUPPORTED_SYMBOLS:
        frames = {}
        ok = True
        for key, timeframe in timeframes.items():
            df = fetch_ohlc(symbol, timeframe, bars=args.bars)
            if df is None or df.empty:
                ok = False
                break
            frames[key] = df

        if not ok:
            continue

        files = {}
        for key, df in frames.items():
            filename = f"{symbol}_{timeframes[key]}.csv"
            df.to_csv(output_dir / filename, index=False)
            files[key] = filename

        meta = {
            "symbol": symbol,
            "timeframes": timeframes,
            "bars": args.bars,
            "files": files,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
        with open(output_dir / "snapshot.json", "w", encoding="utf-8") as handle:
            json.dump(meta, handle, indent=2)

        print(f"Snapshot saved for {symbol} ({timeframes})")
        return 0

    raise SystemExit("Failed to fetch MT5 snapshot for supported symbols.")


if __name__ == "__main__":
    raise SystemExit(main())
