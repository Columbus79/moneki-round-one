import sqlite3

import pytest
from fastapi.testclient import TestClient

from kbqa.server import app
from kbqa.tools import DataTools


@pytest.fixture
def metrics(tmp_path):
    path = tmp_path / "clean.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE sales_clean (order_id, date, store_id, product_id, qty, amount_cents, is_refund)")
        db.executemany(
            "INSERT INTO sales_clean VALUES (?,?,?,?,?,?,?)",
            [
                ("A", "2026-07-01", "S90", "P90", 2, 900, 0),
                ("A", "2026-07-01", "S90", "P91", 1, 301, 0),
                ("B", "2026-07-01", "S90", "P90", 1, 100, 0),
                ("A", "2026-07-02", "S90", "P90", 1, -400, 1),
                ("C", "2026-07-02", "S90", "P90", 9, 0, 0),
                ("D", "2026-07-01", "S91", "P90", 1, 200, 0),
            ],
        )
    tools = DataTools(path)
    yield tools
    tools.close()


def test_summary_uses_positive_orders_and_signed_refunds(metrics):
    result = metrics.query_metrics("2026-07-01", "2026-07-03", " s90 ")
    assert result == {
        "start": "2026-07-01",
        "end": "2026-07-03",
        "store_id": " s90 ",
        "product_id": None,
        "net_revenue": 9.01,
        "refund_amount": 4.0,
        "orders": 2,
        "aov": 4.51,
        "qty": 3,
    }
    filtered = metrics.query_metrics("2026-07-01", "2026-07-03", "S90", "p90")
    assert (filtered["net_revenue"], filtered["orders"], filtered["qty"]) == (6.0, 2, 2)


def test_daily_keeps_refund_date_and_days_with_no_sales(metrics):
    result = metrics.daily_metrics("2026-07-01", "2026-07-03", "S90")
    assert result["days"] == [
        {"date": "2026-07-01", "net_revenue": 13.01, "orders": 2, "aov": 6.51},
        {"date": "2026-07-02", "net_revenue": -4.0, "orders": 0, "aov": None},
        {"date": "2026-07-03", "net_revenue": 0.0, "orders": 0, "aov": None},
    ]
    assert metrics.valid_sales_rows() == 5


@pytest.mark.parametrize("invalid", ["20260701", "2026-W27-3"])
def test_metrics_reject_noncanonical_iso_dates(monkeypatch, invalid):
    from kbqa import server

    class ProbeService:
        def metrics_summary(self, *_args):
            return {"reached_service": True}

    monkeypatch.setattr(server, "service", ProbeService)
    with TestClient(app) as client:
        response = client.get("/api/metrics/summary", params={"start": invalid, "end": "2026-07-03"})
    assert response.status_code == 400
