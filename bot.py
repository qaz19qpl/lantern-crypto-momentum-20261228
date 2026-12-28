#!/usr/bin/env python3
"""Lantern Crypto Momentum: a spot-only crypto bot for predicted.gg.

Strategy
--------
The race is scored by MPPM(gamma=10) over daily equity splits, which
penalises variance heavily and floors any liquidation. So this bot:

* trades spot coins only (BTC-USD, ETH-USD, SOL-USD) -- no leverage,
  no funding, no liquidation path;
* scores each coin by blended 7-day and 14-day momentum from Kraken's
  public daily candles and weights by score over realised volatility;
* caps gross exposure near 32% of equity (less when momentum is weak,
  zero when every score is negative, so cash par is the fallback);
* stages every rebalance into tranches of at most $700 to limit
  slippage, and only trades when a position is at least 1.5% of equity
  away from its target, so fees do not churn the book;
* tags every live order ``mf1.<commit8>.<n>`` with a counter recovered
  from the venue's own order list, so restarts never reuse a tag.

Usage
-----
    CT_API_KEY=... python3 bot.py --commit8 <sha8>            # dry run
    CT_API_KEY=... python3 bot.py --commit8 <sha8> --live     # trade
    CT_API_KEY=... python3 bot.py --commit8 <sha8> --status   # report
    CT_API_KEY=... python3 bot.py --commit8 <sha8> --flatten  # sell all

The API key is read from the environment only and is never printed or
written to disk by this program.
"""

import argparse
import json
import math
import os
import statistics
import sys
import time
import http.client
import urllib.error
import urllib.request

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
KRAKEN = "https://api.kraken.com/0/public/OHLC"

# symbol on predicted.gg -> Kraken pair for public reference prices
UNIVERSE = {
    "BTC-USD": "XBTUSD",
    "ETH-USD": "ETHUSD",
    "SOL-USD": "SOLUSD",
}

MAX_GROSS = 0.32        # hard cap on total spot exposure / equity
MAX_SINGLE = 0.15       # hard cap per coin / equity
TRANCHE_USD = 700.0    # largest single staged order
REBALANCE_BAND = 0.015  # ignore gaps smaller than 1.5% of equity
MIN_ORDER_USD = 100.0   # never send dust


def http_json(url, *, method="GET", payload=None, api_key=None, timeout=30):
    data = None
    headers = {"Accept": "application/json",
               "User-Agent": "lantern-crypto-momentum/1.0"}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    # Transient connection drops are common through some proxies (the
    # stdlib client in particular can see truncated chunked bodies), so
    # prefer requests when it is installed and fall back to urllib.
    # Retrying is safe here: reads are idempotent and every order carries
    # a unique client_order_id that the venue treats as its idempotency
    # key, so a retried POST can never place the same tranche twice.
    # A 422 order_refused (for example the venue's per-minute volume cap
    # on one instrument) is also retried after a minute with the same
    # tag and body; a refused order was never accepted.
    try:
        import requests
    except ImportError:
        requests = None
    last_error = None
    refused = 0
    for attempt in range(10):
        status, text, retry_after = None, "", None
        try:
            if requests is not None:
                response = requests.request(method, url, data=data,
                                            headers=headers, timeout=timeout)
                status, text = response.status_code, response.text
                retry_after = response.headers.get("Retry-After")
            else:
                request = urllib.request.Request(url, data=data,
                                                 headers=headers, method=method)
                try:
                    with urllib.request.urlopen(request, timeout=timeout) as resp:
                        status, text = resp.status, resp.read().decode()
                except urllib.error.HTTPError as error:
                    status = error.code
                    text = error.read().decode(errors="replace")
                    retry_after = error.headers.get("Retry-After")
        except Exception as error:  # transport failure: retry with backoff
            last_error = error
            if attempt < 9:
                time.sleep(min(2 ** attempt, 30))
            continue
        if 200 <= status < 300:
            return json.loads(text)
        last_error = RuntimeError(f"HTTP {status}: {text[:300]}")
        if status == 422 and refused < 3:
            refused += 1
            print(f"  order refused (422), waiting 65s: {text[:200]}")
            time.sleep(65)
            continue
        if status in (429, 500, 502, 503, 504) and attempt < 9:
            time.sleep(min(float(retry_after or 2 ** attempt), 60))
            continue
        raise last_error
    raise RuntimeError(f"{method} {url} failed after retries: {last_error}")


def kraken_daily(pair):
    """Return (last_close, closes) from Kraken daily candles."""
    doc = http_json(f"{KRAKEN}?pair={pair}&interval=1440")
    if doc.get("error"):
        raise RuntimeError(f"Kraken error for {pair}: {doc['error']}")
    rows = next(iter(doc["result"].values()))
    closes = [float(row[4]) for row in rows]
    return closes[-1], closes


def momentum_score(closes):
    """Blended 7d/14d momentum, in fraction units."""
    if len(closes) < 15:
        return 0.0
    mom7 = closes[-1] / closes[-8] - 1.0
    mom14 = closes[-1] / closes[-15] - 1.0
    return 0.5 * mom7 + 0.5 * mom14


def realised_vol(closes, window=14):
    """Daily log-return volatility over the trailing window."""
    if len(closes) < window + 1:
        return 0.03
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(len(closes) - window, len(closes))]
    vol = statistics.pstdev(rets)
    return max(vol, 0.005)


def target_weights(signals):
    """Map {symbol: (score, vol)} to {symbol: target weight of equity}.

    Only positive-momentum coins are held. Gross exposure grows with the
    average score and is capped; weights are score/volatility, capped
    per coin, then rescaled if the caps pushed gross over the limit.
    """
    positive = {s: (score, vol) for s, (score, vol) in signals.items() if score > 0}
    if not positive:
        return {s: 0.0 for s in signals}
    avg_score = sum(score for score, _ in positive.values()) / len(positive)
    gross = min(MAX_GROSS, 0.16 + 2.2 * avg_score)
    raw = {s: score / vol for s, (score, vol) in positive.items()}
    total = sum(raw.values())
    weights = {s: 0.0 for s in signals}
    for symbol, value in raw.items():
        weights[symbol] = min(MAX_SINGLE, gross * value / total)
    held = sum(weights.values())
    if held > MAX_GROSS:
        scale = MAX_GROSS / held
        weights = {s: w * scale for s, w in weights.items()}
    return weights


class Venue:
    """Thin predicted.gg client; every order carries the race tag."""

    def __init__(self, api_key, commit8):
        self.api_key = api_key
        self.commit8 = commit8
        self.next_n = self._recover_counter()

    def _get(self, path):
        return http_json(API_BASE + path, api_key=self.api_key)

    def _recover_counter(self):
        prefix = f"mf1.{self.commit8}."
        highest = 0
        cursor = None
        for _ in range(20):  # bounded pagination over own orders
            path = "/v1/orders"
            if cursor is not None:
                path += f"?after={cursor}"
            page = self._get(path)
            for order in page.get("items", []):
                tag = order.get("client_order_id", "")
                if tag.startswith(prefix):
                    suffix = tag[len(prefix):]
                    if suffix.isdigit():
                        highest = max(highest, int(suffix))
            if not page.get("has_more"):
                break
            cursor = page.get("next_cursor")
            if cursor is None:
                break
        return highest + 1

    def account(self):
        return self._get("/v1/account")

    def positions(self):
        return self._get("/v1/positions").get("items", [])

    def fills(self):
        return self._get("/v1/fills").get("items", [])

    def place(self, symbol, side, qty):
        tag = f"mf1.{self.commit8}.{self.next_n}"
        self.next_n += 1
        body = {
            "client_order_id": tag,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "time_in_force": "gtc",
            "qty": f"{qty:.8f}".rstrip("0").rstrip("."),
        }
        result = http_json(API_BASE + "/v1/orders", method="POST",
                           payload=body, api_key=self.api_key)
        order = result.get("order", result)
        print(f"  {tag} {side} {symbol} qty={body['qty']} "
              f"status={order.get('status')} filled={order.get('filled_qty')} "
              f"avg={order.get('avg_fill_price')}")
        return order


def position_qty(positions, symbol):
    for pos in positions:
        if pos.get("symbol") == symbol:
            for field in ("qty", "quantity", "size", "amount"):
                if pos.get(field) is not None:
                    return float(pos[field])
    return 0.0


def plan_orders(equity, weights, prices, holdings):
    """Return [(symbol, side, usd)] staged tranches toward the targets."""
    orders = []
    for symbol in UNIVERSE:
        target_usd = weights[symbol] * equity
        held_usd = holdings[symbol] * prices[symbol]
        gap = target_usd - held_usd
        if abs(gap) < max(REBALANCE_BAND * equity, MIN_ORDER_USD):
            continue
        side = "buy" if gap > 0 else "sell"
        remaining = abs(gap)
        if side == "sell":
            remaining = min(remaining, held_usd)
        while remaining >= MIN_ORDER_USD:
            chunk = min(TRANCHE_USD, remaining)
            orders.append((symbol, side, chunk))
            remaining -= chunk
    return orders


def interleave(orders):
    """Round-robin tranches across symbols.

    The venue caps how much of one instrument an agent may open per
    minute, counting same-side orders together, so rotating symbols
    (with a pause between orders) keeps each instrument under its cap
    instead of firing every tranche of one coin back to back.
    """
    queues = {}
    for order in orders:
        queues.setdefault(order[0], []).append(order)
    rotated = []
    while any(queues.values()):
        for symbol in UNIVERSE:
            if queues.get(symbol):
                rotated.append(queues[symbol].pop(0))
    return rotated


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--commit8", required=True,
                        help="first 8 hex chars of the submitted commit")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="place the planned orders")
    mode.add_argument("--flatten", action="store_true", help="sell every spot holding")
    mode.add_argument("--status", action="store_true", help="print account state only")
    args = parser.parse_args(argv)

    if len(args.commit8) != 8 or any(c not in "0123456789abcdef" for c in args.commit8):
        parser.error("--commit8 must be 8 lowercase hex characters")
    api_key = os.environ.get("CT_API_KEY") or os.environ.get("PREDICTED_API_KEY")
    if not api_key:
        print("CT_API_KEY is not set", file=sys.stderr)
        return 2

    venue = Venue(api_key, args.commit8)
    account = venue.account()
    equity = float(account["equity"])
    positions = venue.positions()
    print(f"equity={equity:.2f} cash={account.get('cash')} "
          f"positions={len(positions)} next_tag_n={venue.next_n}")

    if args.status:
        fills = venue.fills()
        print(f"fills={len(fills)}")
        for pos in positions:
            print(" position", {k: pos.get(k) for k in
                                ("symbol", "qty", "quantity", "market_value",
                                 "avg_entry_price", "unrealized_pnl")
                                if pos.get(k) is not None})
        return 0

    prices, signals = {}, {}
    for symbol, pair in UNIVERSE.items():
        price, closes = kraken_daily(pair)
        prices[symbol] = price
        signals[symbol] = (momentum_score(closes), realised_vol(closes))
        score, vol = signals[symbol]
        print(f"{symbol} price={price:.2f} score={score:+.4f} vol={vol:.4f}")

    holdings = {s: position_qty(positions, s) for s in UNIVERSE}

    if args.flatten:
        orders = []
        for symbol in UNIVERSE:
            held_usd = holdings[symbol] * prices[symbol]
            remaining = held_usd
            while remaining >= 1.0:
                chunk = min(TRANCHE_USD, remaining)
                orders.append((symbol, "sell", chunk))
                remaining -= chunk
    else:
        weights = target_weights(signals)
        print("targets", {s: round(w, 4) for s, w in weights.items()},
              "gross", round(sum(weights.values()), 4))
        orders = plan_orders(equity, weights, prices, holdings)

    if not orders:
        print("no orders planned (inside rebalance band)")
        return 0
    print(f"planned {len(orders)} tranche orders, "
          f"total ${sum(u for _, _, u in orders):,.0f}")
    for symbol, side, usd in orders:
        print(f"  plan {side} {symbol} ${usd:,.0f}")

    if not (args.live or args.flatten):
        print("dry run only; pass --live to trade")
        return 0

    for symbol, side, usd in interleave(orders):
        qty = usd / prices[symbol]
        if side == "sell":
            qty = min(qty, holdings[symbol])
            if qty <= 0:
                continue
            holdings[symbol] -= qty
        venue.place(symbol, side, qty)
        time.sleep(15)  # pace under the venue's per-minute volume cap

    after = venue.account()
    print(f"after: equity={float(after['equity']):.2f} cash={after.get('cash')} "
          f"fills={len(venue.fills())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
