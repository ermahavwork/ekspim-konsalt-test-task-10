"""Загрузка продаж из ответов API Ozon и Wildberries (здесь — из JSON-файлов).

Каждый адаптер приводит формат площадки к единому виду и передаёт его в
`load()`, который идемпотентно сохраняет продажи по (marketplace, external_id).
"""
import json
from pathlib import Path

from expim.db import iso_date, recalc_fifo, to_kop, upsert_sale


def parse_ozon(payload: dict) -> list[dict]:
    rows = []
    for posting in payload["result"]["postings"]:
        fin = posting.get("financial_data", {})
        for i, item in enumerate(posting["products"]):
            rows.append({
                # заказ Ozon может содержать несколько товаров
                "external_id": f"{posting['posting_number']}:{item['sku']}",
                "date": iso_date(posting["in_process_at"]),
                "sku": str(item["sku"]),
                "qty": int(item["quantity"]),
                "unit_price": to_kop(item["price"]),
                # в имитации расходы заказа относятся к его первой позиции
                "expenses": {
                    "commission": to_kop(fin.get("sale_commission", 0)) if i == 0 else 0,
                    "logistics": to_kop(fin.get("logistics", 0)) if i == 0 else 0,
                    "ads": to_kop(fin.get("advertising", 0)) if i == 0 else 0,
                },
            })
    return rows


def parse_wb(payload: list) -> list[dict]:
    return [{
        "external_id": str(r["srid"]),
        "date": iso_date(r["sale_dt"]),
        "sku": str(r["nm_id"]),
        "qty": int(r["quantity"]),
        "unit_price": to_kop(r["retail_price_withdisc_rub"]),
        "expenses": {
            "commission": to_kop(r.get("ppvz_sales_commission", 0)),
            "logistics": to_kop(r.get("delivery_rub", 0)),
            "ads": to_kop(r.get("advert_rub", 0)),
        },
    } for r in payload]


def load(conn, marketplace: str, rows: list[dict]) -> dict:
    """Сохраняет нормализованные продажи одной транзакцией и пересчитывает FIFO."""
    stats = {"received": len(rows), "inserted": 0, "updated": 0, "unmapped": []}
    with conn:
        for r in rows:
            found = conn.execute(
                "SELECT product_id FROM product_marketplace_ids WHERE marketplace = ? AND external_sku = ?",
                (marketplace, r["sku"]),
            ).fetchone()
            if not found:
                stats["unmapped"].append(r["sku"])
                continue
            _, inserted = upsert_sale(
                conn, marketplace, r["external_id"], r["date"], found[0],
                r["qty"], r["unit_price"], r["expenses"], "api",
            )
            stats["inserted" if inserted else "updated"] += 1
        recalc_fifo(conn)
        conn.execute(
            "INSERT INTO import_runs(marketplace, received, inserted, updated) VALUES (?, ?, ?, ?)",
            (marketplace, stats["received"], stats["inserted"], stats["updated"]),
        )
    return stats


def import_ozon(conn, path) -> dict:
    return load(conn, "ozon", parse_ozon(json.loads(Path(path).read_text(encoding="utf-8"))))


def import_wb(conn, path) -> dict:
    return load(conn, "wb", parse_wb(json.loads(Path(path).read_text(encoding="utf-8"))))
