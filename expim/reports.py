"""Отчёты для дашборда. Суммы в копейках."""

from expim.db import ROOT, iso_date

SQL_DIR = ROOT / "sql"
MONEY = ("revenue", "cogs", "commission", "logistics", "ads", "expenses", "profit")


def _sql(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")


def margin(profit: int, revenue: int):
    return round(profit * 100 / revenue, 1) if revenue else None


def _group(rows: list[dict], key: str) -> list[dict]:
    out = {}
    for r in rows:
        g = out.setdefault(r[key], {key: r[key], "qty": 0, **{k: 0 for k in MONEY}})
        g["qty"] += r["qty"]
        for k in MONEY:
            g[k] += r[k]
    for g in out.values():
        g["margin"] = margin(g["profit"], g["revenue"])
    return sorted(out.values(), key=lambda g: g["profit"], reverse=True)


def dashboard(conn, date_from=None, date_to=None) -> dict:
    date_from = iso_date(date_from) if date_from else "0001-01-01"
    date_to = iso_date(date_to) if date_to else "9999-12-31"
    params = {"date_from": date_from, "date_to": date_to}

    matrix = [dict(r) for r in conn.execute(_sql("pnl_by_product_marketplace.sql"), params)]
    for r in matrix:
        r["margin"] = margin(r["profit"], r["revenue"])

    totals = {k: sum(r[k] for r in matrix) for k in MONEY}
    totals["qty"] = sum(r["qty"] for r in matrix)
    totals["margin"] = margin(totals["profit"], totals["revenue"])

    lots = [dict(r) for r in conn.execute(_sql("stock_as_of.sql"), {"date_to": date_to})]
    stock = {}
    for lot in lots:
        s = stock.setdefault(lot["product"], {"product": lot["product"], "qty": 0, "value": 0})
        s["qty"] += lot["remaining"]
        s["value"] += lot["value"]
    totals["stock_qty"] = sum(s["qty"] for s in stock.values())
    totals["stock_value"] = sum(s["value"] for s in stock.values())

    return {
        "period": {"from": date_from, "to": date_to},
        "totals": totals,
        "by_product": _group(matrix, "product"),
        "by_marketplace": _group(matrix, "marketplace"),
        "matrix": matrix,
        "stock": sorted(stock.values(), key=lambda s: s["value"], reverse=True),
        "lots": lots,
        "sales": sales_detail(conn, date_from, date_to),
        "purchases": [lot for lot in lots if lot["date"] >= date_from],
        "products": [r[0] for r in conn.execute("SELECT name FROM products ORDER BY name")],
    }


def sales_detail(conn, date_from, date_to) -> list[dict]:
    """Продажи периода с разбивкой: какие партии списаны и какие расходы начислены."""
    sales = [dict(r) for r in conn.execute(
        "SELECT s.id, s.date, s.external_id, s.source, m.name AS marketplace, p.name AS product,"
        " s.qty, s.unit_price, s.qty * s.unit_price AS revenue"
        " FROM sales s JOIN products p ON p.id = s.product_id JOIN marketplaces m ON m.code = s.marketplace"
        " WHERE s.date BETWEEN ? AND ? ORDER BY s.date, s.id",
        (date_from, date_to),
    )]
    for s in sales:
        s["allocations"] = [dict(r) for r in conn.execute(
            "SELECT a.purchase_id, pu.date AS purchase_date, a.qty, pu.unit_cost, a.cost"
            " FROM fifo_allocations a JOIN purchases pu ON pu.id = a.purchase_id"
            " WHERE a.sale_id = ? ORDER BY pu.date, pu.id",
            (s["id"],),
        )]
        exp = dict(conn.execute("SELECT type, amount FROM expenses WHERE sale_id = ?", (s["id"],)).fetchall())
        s.update({t: exp.get(t, 0) for t in ("commission", "logistics", "ads")})
        s["cogs"] = sum(a["cost"] for a in s["allocations"])
        s["expenses"] = sum(exp.values())
        s["profit"] = s["revenue"] - s["cogs"] - s["expenses"]
    return sales
