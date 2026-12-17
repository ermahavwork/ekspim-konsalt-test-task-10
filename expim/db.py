"""Хранилище, учёт операций и FIFO-расчёт себестоимости."""
import datetime
import json
import uuid
import sqlite3
from collections import deque
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = Path(__file__).with_name("schema.sql")
EXPENSE_TYPES = ("commission", "logistics", "ads")


class StockError(ValueError):
    """Продажа не обеспечена поступлениями на дату продажи."""


def to_kop(value) -> int:
    """Рубли (число или строка) -> копейки."""
    return int((Decimal(str(value)) * 100).quantize(Decimal(1)))


def iso_date(value) -> str:
    """Проверяет и нормализует дату 'YYYY-MM-DD' (допускается хвост времени)."""
    try:
        return datetime.date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        raise ValueError(f"Некорректная дата: {value!r}") from None


def positive_int(value) -> int:
    if int(value) <= 0:
        raise ValueError("Количество должно быть больше нуля")
    return int(value)


def connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT OR IGNORE INTO marketplaces(code, name) VALUES (?, ?)",
        [("ozon", "Ozon"), ("wb", "Wildberries")],
    )
    conn.commit()
    return conn


def seed(conn, data_dir=ROOT / "data"):
    """Справочник, поступления из catalog.json и продажи из имитации API."""
    from expim import importers

    catalog = json.loads((Path(data_dir) / "catalog.json").read_text(encoding="utf-8"))
    with conn:
        for p in catalog["products"]:
            pid = product_id(conn, p["name"])
            for mp, sku in p["ids"].items():
                conn.execute(
                    "INSERT OR IGNORE INTO product_marketplace_ids VALUES (?, ?, ?)",
                    (mp, sku, pid),
                )
        for p in catalog["purchases"]:
            conn.execute(
                "INSERT INTO purchases(date, product_id, qty, unit_cost) VALUES (?, ?, ?, ?)",
                (p["date"], product_id(conn, p["product"]), p["qty"], to_kop(p["unit_cost"])),
            )
    importers.import_ozon(conn, Path(data_dir) / "ozon_postings.json")
    importers.import_wb(conn, Path(data_dir) / "wb_report.json")


def product_id(conn, name: str) -> int:
    name = name.strip()
    if not name:
        raise ValueError("Не указан товар")
    conn.execute("INSERT OR IGNORE INTO products(name) VALUES (?)", (name,))
    return conn.execute("SELECT id FROM products WHERE name = ?", (name,)).fetchone()[0]


def recalc_fifo(conn):
    """Полный пересчёт списаний FIFO. Вызывается внутри транзакции изменения.

    Продажа списывает партии того же товара в порядке (дата, id) и только
    те, что поступили не позже даты продажи. Полный пересчёт делает
    корректными изменения задним числом.
    """
    lots = {}
    for row in conn.execute("SELECT id, product_id, date, qty, unit_cost FROM purchases ORDER BY date, id"):
        lots.setdefault(row["product_id"], deque()).append([row["id"], row["date"], row["qty"], row["unit_cost"]])

    conn.execute("DELETE FROM fifo_allocations")
    sales = conn.execute(
        "SELECT s.id, s.date, s.qty, s.product_id, p.name FROM sales s"
        " JOIN products p ON p.id = s.product_id ORDER BY s.date, s.id"
    ).fetchall()
    for s in sales:
        queue, need = lots.get(s["product_id"], deque()), s["qty"]
        while need:
            if not queue or queue[0][1] > s["date"]:
                raise StockError(
                    f"Недостаточно остатка «{s['name']}» на {s['date']}: не хватает {need} шт."
                )
            lot = queue[0]
            take = min(need, lot[2])
            conn.execute(
                "INSERT INTO fifo_allocations(sale_id, purchase_id, qty, cost) VALUES (?, ?, ?, ?)",
                (s["id"], lot[0], take, take * lot[3]),
            )
            lot[2] -= take
            need -= take
            if lot[2] == 0:
                queue.popleft()


def add_purchase(conn, date, product, qty, unit_cost) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO purchases(date, product_id, qty, unit_cost) VALUES (?, ?, ?, ?)",
            (iso_date(date), product_id(conn, product), positive_int(qty), to_kop(unit_cost)),
        )
        recalc_fifo(conn)
    return cur.lastrowid


def upsert_sale(conn, marketplace, external_id, date, product_pid, qty, unit_price_kop, expenses_kop, source):
    """Вставка или обновление продажи по (marketplace, external_id). Без commit и пересчёта.

    Возвращает (sale_id, inserted: bool).
    """
    existing = conn.execute(
        "SELECT id FROM sales WHERE marketplace = ? AND external_id = ?", (marketplace, external_id)
    ).fetchone()
    if existing:
        sale_id = existing[0]
        conn.execute(
            "UPDATE sales SET date = ?, product_id = ?, qty = ?, unit_price = ?, source = ?,"
            " updated_at = datetime('now') WHERE id = ?",
            (date, product_pid, qty, unit_price_kop, source, sale_id),
        )
        conn.execute("DELETE FROM expenses WHERE sale_id = ?", (sale_id,))
    else:
        sale_id = conn.execute(
            "INSERT INTO sales(marketplace, external_id, date, product_id, qty, unit_price, source)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (marketplace, external_id, date, product_pid, qty, unit_price_kop, source),
        ).lastrowid
    for type_, amount in expenses_kop.items():
        if amount:
            conn.execute(
                "INSERT INTO expenses(sale_id, type, amount) VALUES (?, ?, ?)", (sale_id, type_, amount)
            )
    return sale_id, not existing


def add_sale(conn, date, marketplace, product, qty, unit_price, commission=0, logistics=0, ads=0) -> int:
    if marketplace not in ("ozon", "wb"):
        raise ValueError("Неизвестная площадка")
    with conn:
        pid = product_id(conn, product)
        sale_id, _ = upsert_sale(
            conn, marketplace, f"manual-{uuid.uuid4().hex[:12]}", iso_date(date), pid, positive_int(qty), to_kop(unit_price),
            {"commission": to_kop(commission), "logistics": to_kop(logistics), "ads": to_kop(ads)},
            "manual",
        )
        recalc_fifo(conn)
    return sale_id


def delete(conn, table, row_id):
    if table not in ("purchases", "sales"):
        raise ValueError("Неизвестный тип операции")
    with conn:
        conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
        recalc_fifo(conn)
