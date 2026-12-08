"""Price action breakout bot: one engine for backtesting and paper trading.

  python bot.py backtest BTCUSDT 1h --days 365
  python bot.py paper BTCUSDT 1m

Uses public candle data only. It has no API keys and cannot place real orders.
"""
import argparse
import csv
import json
import math
import os
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone

API = "https://data-api.binance.vision/api/v3/klines"
SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}


@dataclass
class Config:
    capital: float = 10000
    risk_pct: float = 1.0         # account risked per trade
    reward: float = 2.0           # target distance as a multiple of risk
    swing: int = 5                # candles on each side that confirm a swing
    max_stop_pct: float = 5.0     # skip trades whose stop is further away
    daily_loss_pct: float = 3.0   # no new trades after this loss in a UTC day
    max_leverage: float = 1.0
    fee_pct: float = 0.05         # broker fee per side, % of trade value
    fee_fixed: float = 0.0        # broker fee per order, in account currency
    slippage_pct: float = 0.02    # per side

    def __post_init__(self):
        for f in fields(self):
            v = getattr(self, f.name)
            if not math.isfinite(v) or v < 0 or (v == 0 and f.name not in ("fee_pct", "fee_fixed", "slippage_pct")):
                raise ValueError(f"{f.name} must be a positive number")


class Engine:
    """Feed closed candles in order. A signal at one close fills at the next open."""

    def __init__(self, cfg, trade_from=0):
        self.cfg = cfg
        self.trade_from = trade_from      # earlier candles only warm up the swing levels
        self.equity = cfg.capital
        self.candles, self.trades, self.curve = [], [], []
        self.high = self.low = None       # latest confirmed swing levels
        self.position = self.pending = None
        self.day, self.day_start = None, cfg.capital

    def step(self, candle):
        t, o, h, l, c = candle
        if self.candles and t <= self.candles[-1][0]:
            return                        # duplicate or old candle
        day = t // 86400
        if day != self.day:
            self.day, self.day_start = day, self.equity
        if self.pending:
            self._enter(t, o)
        if self.position:
            self._check_exit(t, o, h, l)
        self.candles.append(candle)
        self._update_swings()
        if t < self.trade_from:
            return
        self._look_for_signal(c)
        self.curve.append((t, self.equity + self._open_pnl(c)))

    def blocked(self):
        return self.equity <= self.day_start * (1 - self.cfg.daily_loss_pct / 100)

    def _fee(self, value):
        return value * self.cfg.fee_pct / 100 + self.cfg.fee_fixed

    def _open_pnl(self, price):
        p = self.position
        return p["side"] * (price - p["entry"]) * p["qty"] if p else 0

    def _enter(self, t, price):
        side, stop = self.pending
        self.pending = None
        entry = price * (1 + side * self.cfg.slippage_pct / 100)
        risk = side * (entry - stop)
        if risk <= 0 or risk / entry > self.cfg.max_stop_pct / 100 or self.equity <= 0 or self.blocked():
            return
        qty = min(self.equity * self.cfg.risk_pct / 100 / risk, self.equity * self.cfg.max_leverage / entry)
        fee = self._fee(entry * qty)
        self.equity -= fee
        self.position = dict(side=side, time=t, entry=entry, stop=stop, target=entry + side * risk * self.cfg.reward,
                             qty=qty, fee=fee)

    def _check_exit(self, t, o, h, l):
        p = self.position
        s = p["side"]
        worst, best = (l, h) if s > 0 else (h, l)
        if s * (worst - p["stop"]) <= 0:          # stop first when both are touched
            price, why = (min if s > 0 else max)(p["stop"], o), "stop"
            price *= 1 - s * self.cfg.slippage_pct / 100
        elif s * (best - p["target"]) >= 0:
            price, why = p["target"], "target"
        else:
            return
        fee = self._fee(price * p["qty"])
        gross = s * (price - p["entry"]) * p["qty"]
        self.equity += gross - fee
        self.trades.append({**p, "exit_time": t, "exit": price, "pnl": gross - fee - p["fee"], "why": why})
        self.position = None

    def _update_swings(self):
        n = self.cfg.swing
        if len(self.candles) < 2 * n + 1:
            return
        window = self.candles[-(2 * n + 1):]
        if window[n][2] == max(x[2] for x in window):
            self.high = window[n][2]
        if window[n][3] == min(x[3] for x in window):
            self.low = window[n][3]

    def _look_for_signal(self, close):
        if self.position or self.high is None or self.low is None or len(self.candles) < 2:
            return
        prev = self.candles[-2][4]
        if prev <= self.high < close:
            self.pending = (1, self.low)
        elif prev >= self.low > close:
            self.pending = (-1, self.high)


def summary(e):
    pnl = [t["pnl"] for t in e.trades]
    wins, losses = sum(x for x in pnl if x > 0), -sum(x for x in pnl if x < 0)
    peak, dd = e.cfg.capital, 0
    for _, v in e.curve:
        peak = max(peak, v)
        dd = max(dd, 1 - v / peak)
    final = e.curve[-1][1] if e.curve else e.cfg.capital
    return {"equity": final, "return": final / e.cfg.capital - 1, "trades": len(pnl),
            "win_rate": sum(x > 0 for x in pnl) / len(pnl) if pnl else 0,
            "profit_factor": wins / losses if losses else None, "drawdown": dd}


def fetch(symbol, interval, start, end=None):
    """Return closed candles from `start` (unix seconds), oldest first."""
    step, out = SECONDS[interval], []
    end = end or time.time()
    while start < end:
        q = urllib.parse.urlencode({"symbol": symbol, "interval": interval, "startTime": int(start * 1000), "limit": 1000})
        with urllib.request.urlopen(f"{API}?{q}", timeout=20) as r:
            rows = json.load(r)
        if not rows:
            break
        out += [(x[0] // 1000, *map(float, x[1:5])) for x in rows if x[0] / 1000 + step <= end]
        start = rows[-1][0] // 1000 + step
    return out


def load_csv(path):
    """CSV columns: time (unix seconds), open, high, low, close."""
    with open(path, newline="") as f:
        return sorted((int(r["time"]), *(float(r[k]) for k in ("open", "high", "low", "close"))) for r in csv.DictReader(f))


def write_atomic(path, text):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def paper(symbol, interval, cfg, state_path, out, once=False):
    """Replay saved candles on start, so a restart rebuilds the exact same state."""
    from dashboard import render
    label, started = f"{symbol} {interval}", int(time.time()) // SECONDS[interval] * SECONDS[interval]
    engine = Engine(cfg, started)
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            saved = json.load(f)
        if saved["label"] != label or saved["config"] != asdict(cfg):
            raise ValueError(f"{state_path} belongs to another market or config; use a different --state file")
        started = saved["started"]
        engine = Engine(cfg, started)
        for c in saved["candles"]:
            engine.step(tuple(c))
    while True:
        try:
            step = SECONDS[interval]
            since = engine.candles[-1][0] + step if engine.candles else time.time() - 300 * step
            new = fetch(symbol, interval, since)
            for c in new:
                engine.step(c)
            if new:
                # ponytail: rewrites full history each candle; switch to SQLite for months of 1m data
                write_atomic(state_path, json.dumps({"label": label, "started": started, "config": asdict(cfg), "candles": engine.candles}))
                write_atomic(out, render(engine, f"{label} paper trading"))
                print(datetime.now(timezone.utc).strftime("%H:%M:%S"), f"close={new[-1][4]} equity={summary(engine)['equity']:.2f} "
                      f"position={engine.position['side'] if engine.position else 0} trades={len(engine.trades)}", flush=True)
        except OSError as err:            # network problem: keep state and retry
            print("Connection problem, retrying:", err, flush=True)
        if once:
            return engine
        time.sleep(min(15, SECONDS[interval] / 4))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=["backtest", "paper"])
    p.add_argument("symbol")
    p.add_argument("interval", choices=SECONDS)
    p.add_argument("--days", type=int, default=365)
    p.add_argument("--csv", help="backtest your own candle file")
    p.add_argument("--state", default="paper_state.json")
    p.add_argument("--once", action="store_true", help="paper mode: update once and exit")
    p.add_argument("--out", default="dashboard.html")
    for f in fields(Config):
        p.add_argument("--" + f.name.replace("_", "-"), type=type(f.default), default=f.default)
    a = p.parse_args()
    try:
        cfg = Config(**{f.name: getattr(a, f.name) for f in fields(Config)})
        if a.mode == "paper":
            paper(a.symbol, a.interval, cfg, a.state, a.out, a.once)
            return
        candles = load_csv(a.csv) if a.csv else fetch(a.symbol, a.interval, time.time() - a.days * 86400)
        if not candles:
            raise ValueError("No candles found")
    except (OSError, ValueError, KeyError) as err:
        p.error(str(err))
    except KeyboardInterrupt:
        return
    from dashboard import render
    e = Engine(cfg)
    for c in candles:
        e.step(c)
    write_atomic(a.out, render(e, f"{a.symbol} {a.interval} backtest"))
    print(json.dumps(summary(e), indent=2))


if __name__ == "__main__":
    main()
