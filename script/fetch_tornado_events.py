#!/usr/bin/env python3
"""Fetch Tornado events (to reconstruct a pool's Merkle tree), resumably.

Reconstructing a Tornado instance's deposit tree requires every ``Deposit`` event, in order.
On a large pool that means scanning the whole chain history, so an **archive node** (or at least
a node that retains full log history) is recommended. This script does that scan in block-range
chunks (auto-shrinking when an RPC rejects a range), and stores only the *minimal* fields needed
to rebuild the tree — plus each event's block and position-in-block — so the dump stays small and
can be **resumed** from a previous run instead of re-reading deep history.

Only ``Deposit`` is needed for the tree (``commitment`` + ``leafIndex``). ``Withdrawal`` is
optional (``nullifierHash``, for spent-tracking); the contract itself answers ``isSpent()``.

Usage:
    uv run python script/fetch_tornado_events.py <ADDRESS> --chain-id 1 --rpc <URL> [options]

Options:
    --rpc URL            JSON-RPC endpoint (else env RPC_URL).
    --chain-id N         Expected chain id; verified against the node.
    --events LIST        Comma list of event names (default: Deposit; e.g. Deposit,Withdrawal).
    --from-block N       Start block (default: auto-detect the contract's deploy block, else 0).
    --to-block N         End block (default: latest).
    --chunk N            Initial block-range window (default: 45000; shrinks on RPC limits).
    --resume FILE        A prior dump; continue from its lastScannedBlock, keeping its events.
    --out FILE           Output JSON (default: tornado_events_<chainId>_<address>.json).
    --save-every N       Persist the dump every N chunks (default: 20) so long runs are resumable.
"""
import argparse
import json
import os
import sys
import time

from web3 import Web3

# Minimal Tornado event ABIs — enough to decode logs without any external artifact.
ABI = [
    {"anonymous": False, "type": "event", "name": "Deposit", "inputs": [
        {"indexed": True, "name": "commitment", "type": "bytes32"},
        {"indexed": False, "name": "leafIndex", "type": "uint32"},
        {"indexed": False, "name": "timestamp", "type": "uint256"}]},
    {"anonymous": False, "type": "event", "name": "Withdrawal", "inputs": [
        {"indexed": False, "name": "to", "type": "address"},
        {"indexed": False, "name": "nullifierHash", "type": "bytes32"},
        {"indexed": True, "name": "relayer", "type": "address"},
        {"indexed": False, "name": "fee", "type": "uint256"}]},
]

# Substrings that signal "block range / result set too big" — shrink the window and retry.
_RANGE_HINTS = ("block range", "too many results", "query returned more than", "range is too large",
                "limit exceeded", "response size", "-32701", "-32005", "exceed maximum",
                "ranges over", "are not supported", "freetier")
_RATE_HINTS = ("rate limit", "too many requests", "429", "request limit", "quota", "capacity")
# Transient network/server errors — retry with backoff (a blip shouldn't kill a long scan).
_NET_HINTS = ("connection aborted", "remote end closed", "connection reset", "read timed out",
              "timed out", "timeout", "max retries", "temporarily unavailable", "gateway",
              "service unavailable", "internal server error", "408", "500", "502", "503",
              "504", "520", "521", "522", "524")


class ThrottledHTTPProvider(Web3.HTTPProvider):
    """HTTPProvider that enforces a minimum interval between *every* JSON-RPC request.

    Keeps the whole run under a requests-per-minute budget (e.g. a free-tier node), across
    getLogs plus every other call (chainId, blockNumber, ...).
    """
    def __init__(self, *args, min_interval=0.0, **kwargs):
        super().__init__(*args, **kwargs)
        self._min_interval = min_interval
        self._last = 0.0

    def make_request(self, method, params):
        if self._min_interval:
            wait = self._min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
        return super().make_request(method, params)


def _minimal(ev, name):
    """Keep only what tree reconstruction needs, plus block + position-in-block."""
    row = {"event": name, "block": ev["blockNumber"], "logIndex": ev["logIndex"]}
    if name == "Deposit":
        row["commitment"] = Web3.to_hex(ev["args"]["commitment"])
        row["leafIndex"] = ev["args"]["leafIndex"]
    elif name == "Withdrawal":
        row["nullifierHash"] = Web3.to_hex(ev["args"]["nullifierHash"])
    return row


def _find_deploy_block(w3, address):
    """Binary-search the first block where the address has code (needs an archive node)."""
    latest = w3.eth.block_number
    try:
        if not w3.eth.get_code(address, block_identifier=latest):
            return 0  # not a contract at latest; scan from 0
        lo, hi = 0, latest
        while lo < hi:
            mid = (lo + hi) // 2
            if w3.eth.get_code(address, block_identifier=mid):
                hi = mid
            else:
                lo = mid + 1
        return lo
    except Exception as exc:  # non-archive node can't serve historical get_code
        print(f"  (deploy-block auto-detect failed: {exc}; starting from block 0)", file=sys.stderr)
        return 0


def _save(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh)
    os.replace(tmp, path)


def fetch(w3, address, names, from_block, to_block, chunk, seen, events, on_flush,
          max_rate_retries=5):
    """Scan [from_block, to_block] in shrinking chunks; append new events. Returns lastScanned.

    On persistent rate-limiting / quota exhaustion (more than `max_rate_retries` consecutive
    hits) it stops gracefully so the caller can save and the run can be resumed later.
    """
    contract = w3.eth.contract(address=Web3.to_checksum_address(address), abi=ABI)
    handlers = {n: getattr(contract.events, n) for n in names}
    last_scanned = from_block - 1
    start = from_block
    chunks = 0
    rate_retries = 0
    while start <= to_block:
        end = min(start + chunk - 1, to_block)
        try:
            for name, handler in handlers.items():
                for ev in handler.get_logs(from_block=start, to_block=end):
                    key = (ev["blockNumber"], ev["logIndex"])
                    if key in seen:
                        continue
                    seen.add(key)
                    events.append(_minimal(ev, name))
        except Exception as exc:
            msg = str(exc).lower()
            if any(h in msg for h in _RANGE_HINTS) and chunk > 1:
                chunk = max(1, chunk // 2)
                print(f"  range rejected at [{start},{end}] -> shrinking chunk to {chunk}", file=sys.stderr)
                continue
            if any(h in msg for h in _RATE_HINTS) or any(h in msg for h in _NET_HINTS):
                rate_retries += 1
                if rate_retries > max_rate_retries:
                    print(f"\n  rate-limit/quota/connection error persists after {max_rate_retries} "
                          f"retries -> stopping at block {last_scanned:,}; resume later with --resume",
                          file=sys.stderr)
                    yield last_scanned
                    return
                backoff = 5 * rate_retries
                print(f"  transient error ({str(exc)[:60]}); sleeping {backoff}s "
                      f"(retry {rate_retries}/{max_rate_retries})", file=sys.stderr)
                time.sleep(backoff)
                continue
            raise
        rate_retries = 0
        last_scanned = end
        start = end + 1
        chunks += 1
        pct = 100 * (last_scanned - from_block + 1) / max(1, to_block - from_block + 1)
        print(f"\r  scanned {last_scanned:,}/{to_block:,} ({pct:5.1f}%)  events={len(events):,}",
              end="", file=sys.stderr, flush=True)
        if chunks % max(1, on_flush) == 0:
            yield last_scanned
    print("", file=sys.stderr)
    yield last_scanned


def main(argv=None):
    p = argparse.ArgumentParser(description="Fetch Tornado events for Merkle-tree reconstruction.")
    p.add_argument("address")
    p.add_argument("--rpc", default=os.getenv("RPC_URL"))
    p.add_argument("--chain-id", type=int, default=None)
    p.add_argument("--events", default="Deposit")
    p.add_argument("--from-block", type=int, default=None)
    p.add_argument("--to-block", type=int, default=None)
    p.add_argument("--chunk", type=int, default=45000)
    p.add_argument("--rate", type=float, default=None,
                   help="Max JSON-RPC requests per minute (throttle every call). Default: no limit.")
    p.add_argument("--max-rate-retries", type=int, default=5,
                   help="Consecutive rate-limit/quota hits before stopping gracefully (default 5).")
    p.add_argument("--user-agent", default=None,
                   help="Custom User-Agent header (some public RPCs, e.g. publicnode, require one).")
    p.add_argument("--parquet", default=None,
                   help="Also merge the results into this Parquet store (append + dedup) at the end.")
    p.add_argument("--resume")
    p.add_argument("--out")
    p.add_argument("--save-every", type=int, default=20)
    args = p.parse_args(argv)

    if not args.rpc:
        p.error("no RPC: pass --rpc or set RPC_URL")
    names = [n.strip() for n in args.events.split(",") if n.strip()]
    for n in names:
        if n not in ("Deposit", "Withdrawal"):
            p.error(f"unknown event {n!r} (supported: Deposit, Withdrawal)")

    # Generous timeout for deep-history getLogs. A custom User-Agent is opt-in via --user-agent
    # (some RPCs, e.g. publicnode, 403 the default python-requests UA; others reject browser UAs).
    headers = {"Content-Type": "application/json"}
    if args.user_agent:
        headers["User-Agent"] = args.user_agent
    min_interval = (60.0 / args.rate) if args.rate else 0.0
    w3 = Web3(ThrottledHTTPProvider(args.rpc, min_interval=min_interval, request_kwargs={
        "timeout": 120, "headers": headers,
    }))
    if args.rate:
        print(f"throttling to <= {args.rate:g} requests/minute ({min_interval:.2f}s between calls)")
    if not w3.is_connected():
        p.error(f"cannot connect to {args.rpc}")
    net = w3.eth.chain_id
    if args.chain_id is not None and net != args.chain_id:
        p.error(f"node chain id {net} != --chain-id {args.chain_id}")
    address = Web3.to_checksum_address(args.address)

    # Resume: keep prior events, continue past the last fully-scanned block.
    events, seen, resume_from = [], set(), None
    if args.resume and os.path.exists(args.resume):
        prev = json.load(open(args.resume))
        events = prev.get("events", [])
        seen = {(e["block"], e["logIndex"]) for e in events}
        resume_from = prev.get("lastScannedBlock")
        if resume_from is None and events:
            resume_from = max(e["block"] for e in events)
        print(f"resuming from {args.resume}: {len(events):,} events, lastScannedBlock={resume_from}")

    if args.from_block is not None:
        from_block = args.from_block
    elif resume_from is not None:
        from_block = resume_from + 1
    else:
        print("auto-detecting contract deploy block...")
        from_block = _find_deploy_block(w3, address)
    to_block = args.to_block if args.to_block is not None else w3.eth.block_number

    out = args.out or f"tornado_events_{net}_{address.lower()}.json"
    state = {"chainId": net, "address": address, "events": events,
             "fromBlock": from_block, "lastScannedBlock": resume_from}

    print(f"fetching {names} for {address} on chain {net}")
    print(f"blocks {from_block:,} -> {to_block:,}  (chunk {args.chunk:,})  -> {out}")
    if from_block > to_block:
        print("nothing to fetch (already up to date)")
    else:
        for last_scanned in fetch(w3, address, names, from_block, to_block, args.chunk,
                                  seen, events, args.save_every, args.max_rate_retries):
            state["lastScannedBlock"] = last_scanned
            state["events"] = events
            _save(out, state)

    state["lastScannedBlock"] = max(to_block, resume_from or to_block) if events else to_block
    state["events"] = sorted(events, key=lambda e: (e["block"], e["logIndex"]))
    _save(out, state)

    deposits = sum(1 for e in events if e["event"] == "Deposit")
    print(f"done: {len(events):,} events ({deposits:,} deposits = tree leaves) "
          f"through block {state['lastScannedBlock']:,}\nwrote {out}")

    if args.parquet:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from events_to_parquet import merge_into_parquet
        df = merge_into_parquet(out, args.parquet)
        print(f"parquet store updated: {args.parquet} ({len(df):,} rows)")


if __name__ == "__main__":
    main()
