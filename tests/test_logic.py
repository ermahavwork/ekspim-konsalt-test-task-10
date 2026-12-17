import json
import tempfile
import unittest
from pathlib import Path

from expim import db, importers, reports


def fresh():
    conn = db.connect(":memory:")
    db.seed(conn)
    return conn


class FifoTest(unittest.TestCase):
    def test_task_data(self):
        d = reports.dashboard(fresh())
        cogs = {(s["date"], s["marketplace"]): s["cogs"] for s in d["sales"]}
        # Ozon А: 1×800 + 1×1000; WB А: 1×1000; Ozon Б: 2×600
        self.assertEqual(cogs, {("2026-12-05", "Ozon"): 180000,
                                ("2026-12-06", "Wildberries"): 100000,
                                ("2026-12-07", "Ozon"): 120000})
        t = d["totals"]
        self.assertEqual((t["revenue"], t["cogs"], t["expenses"], t["profit"]), (690000, 400000, 129000, 161000))
        self.assertEqual(t["margin"], 23.3)
        self.assertEqual({s["product"]: (s["qty"], s["value"]) for s in d["stock"]},
                         {"Товар А": (1, 100000), "Товар Б": (3, 180000)})

    def test_backdated_purchase_recalculates_cogs(self):
        conn = fresh()
        db.add_purchase(conn, "2026-12-02", "Товар А", 1, 500)
        sales = reports.dashboard(conn)["sales"]
        self.assertEqual(sales[0]["cogs"], 80000 + 50000)   # 05.12: партии 01.12 и 02.12
        self.assertEqual(sales[1]["cogs"], 100000)          # 06.12: партия 03.12

    def test_sale_cannot_use_later_purchase(self):
        conn = fresh()
        db.add_purchase(conn, "2026-12-20", "Товар Б", 10, 700)
        with self.assertRaises(db.StockError):
            db.add_sale(conn, "2026-12-10", "wb", "Товар Б", 4, 1200)   # на 10.12 есть только 3 шт.
        # транзакция откатилась: продажи нет, расчёт не изменился
        self.assertEqual(len(reports.dashboard(conn)["sales"]), 3)
        db.add_sale(conn, "2026-12-21", "wb", "Товар Б", 4, 1200)
        last = reports.dashboard(conn)["sales"][-1]
        self.assertEqual(last["cogs"], 3 * 60000 + 1 * 70000)

    def test_delete_purchase_used_by_sale_is_rejected(self):
        conn = fresh()
        with self.assertRaises(db.StockError):
            db.delete(conn, "purchases", 2)   # без партии 03.12 товара А не хватит
        self.assertEqual(reports.dashboard(conn)["totals"]["cogs"], 400000)


class ReportTest(unittest.TestCase):
    def test_period_filter_and_stock_as_of_date(self):
        t = reports.dashboard(fresh(), "2026-12-06", "2026-12-06")["totals"]
        self.assertEqual((t["revenue"], t["cogs"], t["expenses"], t["profit"]), (150000, 100000, 30000, 20000))
        # на 06.12 продажа Б ещё не случилась: А 1×1000 + Б 5×600
        self.assertEqual(t["stock_value"], 100000 + 300000)

    def test_manual_sale_with_expenses(self):
        conn = fresh()
        db.add_sale(conn, "2026-12-08", "ozon", "Товар А", 1, "1499.90", commission="149.99", ads=50)
        s = reports.dashboard(conn)["sales"][-1]
        self.assertEqual((s["revenue"], s["cogs"], s["expenses"], s["profit"]), (149990, 100000, 19999, 29991))


class ImportTest(unittest.TestCase):
    def test_reimport_is_idempotent_and_applies_backdated_changes(self):
        conn = fresh()
        payload = json.loads((db.ROOT / "data" / "wb_report.json").read_text(encoding="utf-8"))
        payload[0]["retail_price_withdisc_rub"] = 1400     # площадка исправила цену задним числом
        payload.append({"srid": "wb.unknown", "sale_dt": "2026-12-06", "nm_id": 999,
                        "quantity": 1, "retail_price_withdisc_rub": 100})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wb.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            stats = importers.import_wb(conn, path)
        self.assertEqual((stats["inserted"], stats["updated"], stats["unmapped"]), (0, 1, ["999"]))
        d = reports.dashboard(conn)
        self.assertEqual(len(d["sales"]), 3)
        self.assertEqual(d["totals"]["revenue"], 690000 - 10000)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0], 9)


if __name__ == "__main__":
    unittest.main()
