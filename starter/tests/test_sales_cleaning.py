import sqlite3
from decimal import Decimal

import pytest

from kbqa.cleaning import build_clean_db, parse_amount, parse_date, parse_qty


def test_cleaning_deduplicates_detail_rows_not_orders(tmp_path):
    source = tmp_path / "source.db"
    with sqlite3.connect(source) as db:
        db.executescript(
            """
            CREATE TABLE stores (store_id, store_name, category, district);
            CREATE TABLE products (product_id, product_name, product_category, unit_price);
            CREATE TABLE sales (order_id, date, store_id, product_id, qty, amount, payment);
            INSERT INTO stores VALUES (' s90 ', 'Sample Store', 'Restaurant', 'Sample');
            INSERT INTO products VALUES (' p90 ', 'A', 'Sample', 100), ('P91', 'B', 'Sample', 1);
            """
        )
        db.executemany(
            "INSERT INTO sales VALUES (?,?,?,?,?,?,?)",
            [
                ("multi", "25-07-2026", "s90", "p90", "2", "¥12.40", "Card"),
                ("multi", "2026/7/25", " S90 ", " P90 ", "2", "12.4", "Card"),
                ("multi", "2026-07-25", "S90", "P91", "1", "4.00", "Card"),
                ("multi", "2026-07-26", "S90", "P90", "1", "-6.20", "Card"),
                ("bad-date", "31-06-2026", "S90", "P91", "1", "4.00", "Card"),
                ("no-amount", "2026-07-25", "S90", "P91", "1", "", "Card"),
                ("bad-qty", "2026-07-25", "S90", "P91", "0", "4.00", "Card"),
                ("bad-store", "2026-07-25", "S99", "P91", "1", "4.00", "Card"),
                ("bad-product", "2026-07-25", "S90", "P99", "1", "4.00", "Card"),
            ],
        )

    target = tmp_path / "clean.db"
    report = build_clean_db(source, target)

    with sqlite3.connect(target) as db:
        details = db.execute(
            "SELECT date, store_id, product_id, qty, amount_cents FROM sales_clean ORDER BY date, product_id"
        ).fetchall()
        assert details == [
            ("2026-07-25", "S90", "P90", 2, 1240),
            ("2026-07-25", "S90", "P91", 1, 400),
            ("2026-07-26", "S90", "P90", 1, -620),
        ]
        assert db.execute("SELECT store_id FROM stores").fetchone()[0] == "S90"
        assert db.execute("SELECT product_id FROM products ORDER BY product_id").fetchall() == [("P90",), ("P91",)]
    assert (report.kept_rows, report.kept_sales_rows, report.kept_refund_rows) == (3, 2, 1)
    assert list(report.removed.values()) == [1, 1, 1, 1, 1, 1]


def test_old_pos_dates_are_day_first():
    assert parse_date("07-06-2026").isoformat() == "2026-06-07"
    assert parse_date("25-07-2026").isoformat() == "2026-07-25"


@pytest.mark.parametrize("value", ["1.9", "NaN", "Infinity"])
def test_quantity_rejects_fractional_and_nonfinite_values(value):
    assert parse_qty(value) is None


def test_money_and_quantity_accept_numbers_from_sqlite():
    assert parse_amount(0) == (0, "ok")
    assert parse_amount(Decimal("12.50")) == (1250, "ok")
    assert parse_amount(" ¥ 12.50 ") == (1250, "ok")
    assert parse_amount("1¥2") == (None, "bad")
    assert parse_amount("Infinity") == (None, "bad")
    assert parse_qty(3) == 3
