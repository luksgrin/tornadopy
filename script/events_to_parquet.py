#!/usr/bin/env python3
"""Convert / merge a Tornado events JSON dump into a Parquet store (append + dedup).

The Parquet file is the accumulating store: each run reads the JSON dump produced by
``fetch_tornado_events.py`` and merges its events into the Parquet, de-duplicating by
``(block, logIndex)`` and keeping everything ordered. Re-running is idempotent, so after
fetching the latest state you just merge again and the new events are appended in place.

Usage:
    uv run python script/events_to_parquet.py <events.json> [--parquet <store.parquet>]

If ``--parquet`` is omitted it defaults to ``data/<json-stem>.parquet`` (the data/ directory
is created if needed).
"""
import argparse
import json
from pathlib import Path

import pandas as pd


def merge_into_parquet(json_path: str, parquet_path: str) -> pd.DataFrame:
    """Merge the events in `json_path` into `parquet_path` (append + dedup + sort). Returns the store."""
    events = json.load(open(json_path)).get("events", [])
    df_new = pd.DataFrame(events)

    parquet = Path(parquet_path)
    parquet.parent.mkdir(parents=True, exist_ok=True)
    if parquet.exists():
        df = pd.concat([pd.read_parquet(parquet), df_new], ignore_index=True)
    else:
        df = df_new

    if df.empty:
        df.to_parquet(parquet, index=False)
        return df

    # One row per on-chain log: (block, logIndex) is the unique key.
    df = df.drop_duplicates(subset=["block", "logIndex"], keep="last")
    # leafIndex is integer but goes NaN for non-Deposit rows -> nullable Int keeps it clean.
    if "leafIndex" in df.columns:
        df["leafIndex"] = df["leafIndex"].astype("Int64")
    df = df.sort_values(["block", "logIndex"]).reset_index(drop=True)

    df.to_parquet(parquet, index=False)
    return df


def main(argv=None):
    p = argparse.ArgumentParser(description="Merge a Tornado events JSON dump into a Parquet store.")
    p.add_argument("json_path", help="events JSON produced by fetch_tornado_events.py")
    p.add_argument("--parquet", help="output Parquet path (default: <json_path>.parquet)")
    args = p.parse_args(argv)

    parquet_path = args.parquet or str(Path("data") / (Path(args.json_path).stem + ".parquet"))
    df = merge_into_parquet(args.json_path, parquet_path)
    deposits = int((df["event"] == "Deposit").sum()) if "event" in df.columns else 0
    print(f"wrote {parquet_path}: {len(df):,} rows ({deposits:,} deposits)")


if __name__ == "__main__":
    main()
