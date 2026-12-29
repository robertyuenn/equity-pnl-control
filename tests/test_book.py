"""A two-day book small enough to check by hand."""

import pandas as pd
import pytest

from pnl_control.book import Records, Shared, explain_days, load, save
from pnl_control.errors import PnlError

FRI, MON = pd.Timestamp("2026-11-06"), pd.Timestamp("2026-11-09")


def shared():
    return Shared(
        instruments=pd.DataFrame(
            [
                ("AAA", "SHARE", "AAA", None, pd.NaT, 1),
                ("IDX", "FUTURE", "IDX", None, pd.NaT, 50),
                ("AAA-C100", "CALL", "AAA", 100.0, pd.Timestamp("2027-01-05"), 1000),
            ],
            columns=["instrument_id", "kind", "underlying", "strike", "expiry", "multiplier"],
        ),
        rates=pd.DataFrame({"date": [FRI, MON], "rate": [0.035, 0.036]}),
    )


def records(**changes):
    tables = {
        "positions": pd.DataFrame(
            {"date": MON, "instrument_id": ["AAA", "IDX", "AAA-C100"], "quantity": [500, -4, 10]}
        ),
        "trades": pd.DataFrame(
            [("T1", MON, "AAA", 300, 102.0, 25.0)],
            columns=["trade_id", "date", "instrument_id", "quantity", "price", "fee"],
        ),
        "closes": pd.DataFrame(
            {"date": [FRI, FRI, MON, MON], "item": ["AAA", "IDX"] * 2,
             "close": [100.0, 20_000.0, 103.0, 20_150.0]}
        ),
        "vols": pd.DataFrame(
            {"date": [FRI, MON], "instrument_id": "AAA-C100", "vol": [0.25, 0.27]}
        ),
        "dividends": pd.DataFrame({"date": [MON], "instrument_id": ["AAA"], "per_share": [0.4]}),
        "reported": pd.DataFrame(columns=["date", "instrument_id", "pnl"]),
    }  # fmt: skip
    return Records(**(tables | changes))


def test_whole_book_by_hand():
    book = records()
    days = explain_days(book, book, shared()).set_index("instrument_id")
    assert days.loc["AAA", "total"] == pytest.approx(500 * 3 + 300 * 1 + 500 * 0.4 - 25)
    assert days.loc["IDX", "total"] == pytest.approx(-4 * 50 * 150)
    # The option is the first reference case: 10 contracts of 1,000 shares, over a weekend
    assert days.loc["AAA-C100", "total"] == pytest.approx(19948.4018, abs=6e-5)
    assert days.loc["AAA-C100", "theta"] == pytest.approx(-1148.8120, abs=6e-5)


def test_front_office_opens_with_the_control_marks_and_keeps_its_reported_total():
    control = records()
    closes = control.closes.assign(close=[1.0, 1.0, 104.0, 20_150.0])  # Friday is ignored
    reported = pd.DataFrame({"date": [MON], "instrument_id": ["IDX"], "pnl": [-29_000.0]})
    desk = records(closes=closes, reported=reported)
    days = explain_days(desk, control, shared()).set_index("instrument_id")
    assert days.loc["AAA", "delta"] == pytest.approx(500 * 4)
    assert days.loc["IDX", "revalued"] == pytest.approx(-30_000)
    assert days.loc["IDX", "total"] == -29_000
    assert days.loc["IDX", "unexplained"] == pytest.approx(1_000)


def test_missing_or_repeated_market_data_stops():
    book = records()
    for closes in (book.closes.iloc[:3], pd.concat([book.closes, book.closes.iloc[:1]])):
        broken = records(closes=closes)
        with pytest.raises(PnlError):
            explain_days(broken, broken, shared())


def test_save_and_load_give_the_same_answer(tmp_path):
    save(records(), tmp_path / "control")
    save(shared(), tmp_path / "shared")
    book, facts = load(Records, tmp_path / "control"), load(Shared, tmp_path / "shared")
    pd.testing.assert_frame_equal(
        explain_days(book, book, facts), explain_days(records(), records(), shared())
    )
