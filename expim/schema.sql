-- Схема прототипа. Все денежные суммы — целые копейки, даты — ISO 'YYYY-MM-DD'.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS products (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS marketplaces (
    code TEXT PRIMARY KEY,          -- 'ozon', 'wb'
    name TEXT NOT NULL
);

-- Один товар — разные идентификаторы на разных площадках.
CREATE TABLE IF NOT EXISTS product_marketplace_ids (
    marketplace  TEXT    NOT NULL REFERENCES marketplaces(code),
    external_sku TEXT    NOT NULL,
    product_id   INTEGER NOT NULL REFERENCES products(id),
    PRIMARY KEY (marketplace, external_sku)
);

-- Поступление = партия (лот) для FIFO.
CREATE TABLE IF NOT EXISTS purchases (
    id         INTEGER PRIMARY KEY,
    date       TEXT    NOT NULL,
    product_id INTEGER NOT NULL REFERENCES products(id),
    qty        INTEGER NOT NULL CHECK (qty > 0),
    unit_cost  INTEGER NOT NULL CHECK (unit_cost >= 0)
);

-- Продажа. (marketplace, external_id) — ключ идемпотентной загрузки из API.
CREATE TABLE IF NOT EXISTS sales (
    id          INTEGER PRIMARY KEY,
    marketplace TEXT    NOT NULL REFERENCES marketplaces(code),
    external_id TEXT    NOT NULL,
    date        TEXT    NOT NULL,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    qty         INTEGER NOT NULL CHECK (qty > 0),
    unit_price  INTEGER NOT NULL CHECK (unit_price >= 0),
    source      TEXT    NOT NULL DEFAULT 'manual',   -- 'manual' | 'api'
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (marketplace, external_id)
);

-- Расходы площадки, привязанные к продаже.
CREATE TABLE IF NOT EXISTS expenses (
    id      INTEGER PRIMARY KEY,
    sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    type    TEXT    NOT NULL CHECK (type IN ('commission', 'logistics', 'ads')),
    amount  INTEGER NOT NULL CHECK (amount >= 0),
    UNIQUE (sale_id, type)
);

-- Результат FIFO: какая продажа списала сколько единиц из какой партии.
-- Производная таблица, полностью пересчитывается после любого изменения.
CREATE TABLE IF NOT EXISTS fifo_allocations (
    sale_id     INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    purchase_id INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
    qty         INTEGER NOT NULL CHECK (qty > 0),
    cost        INTEGER NOT NULL,
    PRIMARY KEY (sale_id, purchase_id)
);

-- Журнал загрузок из API маркетплейсов.
CREATE TABLE IF NOT EXISTS import_runs (
    id          INTEGER PRIMARY KEY,
    marketplace TEXT    NOT NULL REFERENCES marketplaces(code),
    started_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    received    INTEGER NOT NULL,
    inserted    INTEGER NOT NULL,
    updated     INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS sales_date_idx     ON sales(date);
CREATE INDEX IF NOT EXISTS purchases_prod_idx ON purchases(product_id, date);
CREATE INDEX IF NOT EXISTS alloc_purchase_idx ON fifo_allocations(purchase_id);
