"""A small book that can be checked by hand, Friday to Tuesday."""

import pandas as pd
import pytest

from pnl_control.book import Records, Shared, explain_days, load, roll_forward, save
from pnl_control.errors import PnlError

FRI, MON, TUE = (pd.Timestamp(f"2026-11-{day:02d}") for day in (6, 9, 10))
TRADE_COLUMNS = ["trade_id", "trade_date", "booked", "action", "instrument_id", "quantity",
                 "price", "fee"]  # fmt: skip


def shared():
    return Shared(
        instruments=pd.DataFrame(
            [
                ("AAA", "SHARE", "AAA", None, pd.NaT, 1),
                ("IDX-F", "FUTURE", "IDX-F", None, pd.Timestamp("2026-12-30"), 50),
                ("IDX-P19000", "PUT", "IDX", 19_000.0, pd.Timestamp("2026-11-30"), 50),
                ("IDX-C20000", "CALL", "IDX", 20_000.0, MON, 50),
            ],
            columns=["instrument_id", "kind", "underlying", "strike", "expiry", "multiplier"],
        ),
        rates=pd.DataFrame(
            {"date": [FRI, MON, TUE], "rate": [0.035, 0.0345, 0.0345], "dividend_yield": 0.03}
        ),
    )


def records(**changes):
    closes = {"AAA": [50.0, 49.2, 49.0], "IDX-F": [20_000.0, 20_150.0, 20_100.0],
              "IDX": [20_000.0, 19_400.0, 19_500.0]}  # fmt: skip
    tables = {
        # The call expires on Monday out of the money, so it is gone from Monday's close
        "positions": pd.DataFrame(
            [(FRI, "AAA", 20_000), (FRI, "IDX-F", -4), (FRI, "IDX-P19000", -3),
             (FRI, "IDX-C20000", 2),
             (MON, "AAA", 23_000), (MON, "IDX-F", -4), (MON, "IDX-P19000", -3),
             (TUE, "AAA", 23_000), (TUE, "IDX-F", -4), (TUE, "IDX-P19000", -3)],
            columns=["date", "instrument_id", "quantity"],
        ),
        "trades": pd.DataFrame(
            [("T1", MON, MON, "NEW", "AAA", 3_000, 49.0, 120.0),
             ("S1", MON, MON, "SETTLE", "IDX-C20000", -2, 0.0, 0.0)],
            columns=TRADE_COLUMNS,
        ),
        "closes": pd.DataFrame(
            [(day, item, prices[i]) for item, prices in closes.items()
             for i, day in enumerate((FRI, MON, TUE))],
            columns=["date", "item", "close"],
        ),
        "vols": pd.DataFrame(
            [(FRI, "IDX-P19000", 0.26, 1.0), (MON, "IDX-P19000", 0.29, 1.0),
             (TUE, "IDX-P19000", 0.29, 1.0), (FRI, "IDX-C20000", 0.2, 1.0)],
            columns=["date", "instrument_id", "vol", "half_spread"],
        ),
        "dividends": pd.DataFrame(
            [(MON, MON, "AAA", 0.5)], columns=["ex_date", "booked", "instrument_id", "per_share"]
        ),
        "reported": pd.DataFrame(columns=["date", "instrument_id", "pnl"]),
    }  # fmt: skip
    return Records(**(tables | changes))


def monday(book):
    days = explain_days(book, shared())
    return days[days["date"] == MON].set_index("instrument_id")


def test_whole_book_by_hand():
    day = monday(records())
    # 20,000 shares lose 0.80 and earn 0.50; 3,000 bought today gain 0.20 and earn no dividend
    assert day.loc["AAA", "delta"] == pytest.approx(-16_000)
    assert day.loc["AAA", "dividends"] == pytest.approx(10_000)
    assert day.loc["AAA", "new_trades"] == pytest.approx(600)
    assert day.loc["AAA", "total"] == pytest.approx(-16_000 + 10_000 + 600 - 120)
    assert day.loc["IDX-F", "total"] == pytest.approx(-30_000)
    # The put is the reference case: short 3 puts over a weekend
    assert day.loc["IDX-P19000", "total"] == pytest.approx(-28623.8528, abs=6e-5)
    assert day.loc["IDX-P19000", "unexplained"] == pytest.approx(-879.8385, abs=6e-5)
    # The call expires worthless: the whole opening value is lost
    call = day.loc["IDX-C20000"]
    assert call["total"] == pytest.approx(-2 * 50 * call["open_value"])


def test_roll_forward_by_hand_and_zero():
    table = roll_forward(records(), shared())
    first = table.iloc[0]
    # Cash on Monday: pay for 3,000 shares and the fee, receive the dividend, pay the futures loss
    assert first["closing_cash"] == pytest.approx(-3_000 * 49 - 120 + 10_000 - 30_000)
    assert table["difference"].abs().max() < 1e-6


def test_roll_forward_shows_a_position_that_does_not_match_the_trades():
    book = records()
    wrong = book.positions.copy()
    wrong.loc[(wrong["date"] == MON) & (wrong["instrument_id"] == "AAA"), "quantity"] = 22_000
    table = roll_forward(records(positions=wrong), shared())
    assert table["difference"].iloc[0] == pytest.approx(1_000 * 49.2)


def test_reported_total_is_kept_and_the_gap_is_unexplained():
    reported = pd.DataFrame({"date": [MON], "instrument_id": ["IDX-F"], "pnl": [-29_000.0]})
    book = records(reported=reported)
    line = monday(book).loc["IDX-F"]
    assert (line["revalued"], line["total"]) == (pytest.approx(-30_000), -29_000)
    assert line["unexplained"] == pytest.approx(1_000)
    assert roll_forward(book, shared())["difference"].iloc[0] == pytest.approx(1_000)


def test_a_late_correction_brings_the_total_back():
    """A trade forgotten on Monday and booked on Tuesday gives the same two-day P&L."""
    right = records()
    positions = right.positions.copy()
    positions.loc[
        (positions["date"] == MON) & (positions["instrument_id"] == "AAA"), "quantity"
    ] = 20_000
    late = records(positions=positions, trades=right.trades.assign(booked=[TUE, MON]))
    totals = [explain_days(book, shared())["total"].sum() for book in (right, late)]
    assert totals[0] == pytest.approx(totals[1])
    assert roll_forward(late, shared())["difference"].abs().max() < 1e-6


def test_missing_repeated_or_unknown_data_stops():
    book = records()
    broken = [
        records(closes=book.closes.iloc[1:]),
        records(closes=pd.concat([book.closes, book.closes.iloc[:1]])),
        records(trades=book.trades.assign(instrument_id="NOPE")),
        records(trades=book.trades.assign(booked=pd.Timestamp("2026-11-08"))),
        records(vols=book.vols.assign(vol=None)),
    ]
    for bad in broken:
        with pytest.raises(PnlError):
            explain_days(bad, shared())


def test_save_and_load_give_the_same_answer(tmp_path):
    save(records(), tmp_path / "control")
    save(shared(), tmp_path / "shared")
    book, facts = load(Records, tmp_path / "control"), load(Shared, tmp_path / "shared")
    pd.testing.assert_frame_equal(
        explain_days(book, facts), explain_days(records(), shared()), check_dtype=False
    )
