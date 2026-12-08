from bot import Config, Engine

CFG = Config(swing=1, max_stop_pct=20, fee_pct=0, slippage_pct=0)


def run(candles, cfg=CFG):
    e = Engine(cfg)
    for i, c in enumerate(candles):
        e.step((i * 3600, *c))
    return e


# swing high 110, swing low 95, then a close above 110
SETUP = [(100, 105, 99, 104), (104, 110, 103, 106), (106, 107, 98, 99), (99, 100, 95, 98), (98, 108, 97, 107), (107, 112, 106, 111)]


def test_enters_next_open_and_hits_target():
    e = run(SETUP + [(111, 113, 110, 112), (112, 144, 111, 143)])
    t = e.trades[0]
    assert (t["side"], t["entry"], t["stop"], t["exit"], t["why"]) == (1, 111, 95, 143, "target")
    assert round(t["pnl"], 6) == 200          # 1% risk x 2 reward


def test_stop_wins_when_both_are_touched():
    e = run(SETUP + [(111, 150, 90, 120)])
    assert e.trades[0]["why"] == "stop" and round(e.trades[0]["pnl"], 6) == -100


def test_gap_through_stop_fills_at_open():
    e = run(SETUP + [(111, 112, 110, 111), (80, 85, 79, 84)])
    assert e.trades[0]["exit"] == 80


def test_daily_loss_limit_blocks_entry():
    e = run(SETUP)
    assert e.pending
    e.equity = e.day_start * 0.96
    e.step((6 * 3600, 111, 112, 110, 111))
    assert e.position is None


def test_wide_stop_is_skipped():
    assert run(SETUP + [(111, 112, 110, 111)], Config(swing=1)).position is None


def test_warm_up_candles_do_not_trade():
    e = Engine(CFG, trade_from=6 * 3600)
    for i, c in enumerate(SETUP + [(111, 112, 110, 111)]):
        e.step((i * 3600, *c))
    assert e.high == 112 and not e.position and len(e.curve) == 1


def test_costs_match_equity_and_duplicates_are_ignored():
    e = run(SETUP + [(111, 113, 110, 112), (112, 150, 111, 143)], Config(swing=1, max_stop_pct=20, fee_fixed=5))
    assert e.trades[0]["fee"] > 5
    assert abs(e.equity - 10000 - sum(t["pnl"] for t in e.trades)) < 1e-6
    n = len(e.candles)
    e.step(e.candles[-1])
    assert len(e.candles) == n


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
