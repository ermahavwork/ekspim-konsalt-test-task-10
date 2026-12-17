# Задание 1. Архитектура и структура данных

## Принципы

1. **Единое ядро учёта.** Товары, партии, операции продаж и финансовые проводки хранятся в одной БД (PostgreSQL в продуктиве, SQLite в прототипе). Все модули читают из него и пишут в него, а не держат свои копии данных.
2. **Сырые данные отдельно от учётных.** Ответ API маркетплейса сначала сохраняется как есть (raw), потом нормализуется в учётные таблицы. Нормализацию можно повторить в любой момент без повторного запроса к API.
3. **Производные данные пересчитываемы.** Списания FIFO, остатки и отчёты — не первичные данные. Их можно полностью пересчитать из поступлений и продаж. Поэтому изменение задним числом не ломает учёт: пересчитываем затронутый товар с даты изменения.
4. **Идемпотентность.** Каждая внешняя операция имеет естественный ключ `(marketplace, external_id)`. Повторная загрузка обновляет запись, а не создаёт дубль.
5. **Деньги — целые копейки**, даты операций хранятся отдельно от времени загрузки.

## Схема архитектуры

```mermaid
flowchart LR
    subgraph Sources[Источники]
        OZ[Ozon Seller API]
        WB[Wildberries API]
        MAN[Ручной ввод / 1С / Excel]
    end

    subgraph Integration[Интеграционный слой]
        SCH[Планировщик задач<br/>cron / очередь]
        AOZ[Адаптер Ozon]
        AWB[Адаптер WB]
        RAW[(raw_payloads<br/>сырые ответы)]
        NORM[Нормализация<br/>+ сопоставление SKU]
    end

    subgraph Core[Ядро учёта — единая БД]
        CAT[Справочники:<br/>товары, SKU площадок]
        OPS[Операции:<br/>поступления, продажи,<br/>возвраты, расходы]
        FIFO[FIFO-движок<br/>списания партий]
        FIN[Финансовые проводки]
    end

    subgraph Modules[Модули]
        REP[Управленческая отчётность]
        STK[Склад и остатки]
        PUR[Закупки]
        AI[Ассистенты и агенты<br/>через API ядра]
    end

    OZ --> AOZ
    WB --> AWB
    SCH --> AOZ & AWB
    AOZ & AWB --> RAW --> NORM --> OPS
    MAN --> OPS
    CAT --- NORM
    OPS --> FIFO --> FIN
    OPS --> FIN
    FIN --> REP
    FIFO --> STK
    OPS --> PUR
    Core -. REST API + события .-> Modules
```

В прототипе это упрощено: адаптеры читают JSON-файлы с ответами в формате API (`data/ozon_postings.json`, `data/wb_report.json`), а модуль один — управленческая аналитика.

## Сущности и связи

```mermaid
erDiagram
    products ||--o{ product_marketplace_ids : "SKU на площадках"
    marketplaces ||--o{ product_marketplace_ids : ""
    products ||--o{ purchases : "партии"
    suppliers ||--o{ purchases : ""
    warehouses ||--o{ purchases : ""
    products ||--o{ sales : ""
    marketplaces ||--o{ sales : ""
    sales ||--o{ returns : ""
    sales ||--o{ fifo_allocations : "списано"
    purchases ||--o{ fifo_allocations : "из партии"
    sales ||--o{ expenses : "расходы продажи"
    marketplaces ||--o{ expenses : "расходы без продажи"
    sales ||--o{ ledger_entries : ""
    purchases ||--o{ ledger_entries : ""
    expenses ||--o{ ledger_entries : ""
    returns ||--o{ ledger_entries : ""
    import_runs ||--o{ raw_payloads : ""
```

| Сущность | Смысл |
|---|---|
| `products` | Внутренний товар — единый для всех площадок. |
| `product_marketplace_ids` | Соответствие внутреннего товара идентификатору площадки (Ozon SKU/offer_id, WB nm_id). Один товар — много идентификаторов. |
| `purchases` | Поступление = партия: дата, количество, цена закупки. Основа FIFO. |
| `sales` | Продажа на площадке; ключ `(marketplace, external_id)`. |
| `returns` | Возврат: ссылка на продажу, количество; возвращённые единицы обратно в остаток по себестоимости исходного списания. |
| `expenses` | Расходы площадки: комиссия, логистика, реклама, хранение, штрафы. Привязаны к продаже, если площадка это даёт, иначе к товару/площадке/периоду. |
| `fifo_allocations` | Результат FIFO: продажа × партия × количество × стоимость. Отсюда берутся себестоимость продаж, остатки и детализация. |
| `ledger_entries` | Финансовые проводки (выручка, себестоимость, расходы, возвраты) со ссылкой на исходную операцию. Единый источник для P&L, ДДС и будущих отчётов. |
| `import_runs`, `raw_payloads` | Журнал загрузок и сырые ответы API — для аудита, повторной нормализации и контроля полноты. |

### Как связаны поступления, товары, продажи и финансы

```
purchases (партия) ──┐
                     ├── fifo_allocations ── sales ── expenses
products ────────────┘           │              │         │
                                 ▼              ▼         ▼
                         ledger_entries: COGS  REVENUE  EXPENSE
                                 └──────── P&L / маржинальность ───────┘
```

Любая цифра в отчёте раскладывается до строк `ledger_entries`, а каждая проводка ссылается на исходную операцию — так работает детализация «из чего сложился показатель».

## Структура БД

Схема прототипа — [`expim/schema.sql`](../expim/schema.sql) (products, marketplaces, product_marketplace_ids, purchases, sales, expenses, fifo_allocations, import_runs).
Таблицы целевой схемы, которых в прототипе нет:

```sql
CREATE TABLE warehouses (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, marketplace TEXT REFERENCES marketplaces(code));
CREATE TABLE suppliers  (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, inn TEXT);

-- к purchases добавляются supplier_id, warehouse_id, document_no, currency, landed_cost (доставка до склада)

CREATE TABLE returns (
    id          BIGSERIAL PRIMARY KEY,
    marketplace TEXT NOT NULL,
    external_id TEXT NOT NULL,
    sale_id     BIGINT REFERENCES sales(id),
    date        DATE NOT NULL,
    qty         INTEGER NOT NULL CHECK (qty > 0),
    restockable BOOLEAN NOT NULL DEFAULT TRUE,  -- брак списывается в убыток
    UNIQUE (marketplace, external_id)
);

CREATE TABLE ledger_entries (
    id           BIGSERIAL PRIMARY KEY,
    date         DATE NOT NULL,
    account      TEXT NOT NULL,   -- revenue | cogs | commission | logistics | ads | storage | penalty | refund
    amount       BIGINT NOT NULL, -- копейки, со знаком
    product_id   BIGINT REFERENCES products(id),
    marketplace  TEXT REFERENCES marketplaces(code),
    source_type  TEXT NOT NULL,   -- sale | purchase | expense | return
    source_id    BIGINT NOT NULL
);
CREATE INDEX ON ledger_entries (date, account);

CREATE TABLE raw_payloads (
    id            BIGSERIAL PRIMARY KEY,
    import_run_id BIGINT REFERENCES import_runs(id),
    endpoint      TEXT NOT NULL,
    period_from   DATE, period_to DATE,
    payload       JSONB NOT NULL,
    hash          TEXT NOT NULL,          -- не сохраняем одинаковые ответы дважды
    received_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

## Интеграция с Ozon и Wildberries

* **Адаптер на каждую площадку** (`expim/importers.py`: `parse_ozon`, `parse_wb`) переводит формат площадки в единый вид: `external_id, date, sku, qty, unit_price, expenses{...}`. Всё, что дальше (`load`), от площадки не зависит. Новая площадка (Яндекс Маркет) — это ещё один адаптер.
* **Источники данных в API:** Ozon — список отправлений FBO/FBS и финансовые транзакции (`/v3/finance/transaction/list`); WB — отчёт о реализации (`reportDetailByPeriod`), продажи и заказы statistics-api. Отчёт о реализации — финансово «истинный» источник, оперативные продажи — для ежедневного мониторинга.
* **Сопоставление SKU** через `product_marketplace_ids`. Незнакомые SKU не теряются: попадают в список «без сопоставления» в результате загрузки, чтобы менеджер связал их с товаром.
* **Идемпотентный upsert** по `(marketplace, external_id)`; после загрузки — пересчёт FIFO. Повторная загрузка того же периода безопасна, а изменения задним числом применяются автоматически.
* **Скользящее окно**: каждый запуск забирает не только новые данные, но и последние N дней (у WB отчёты корректируются до нескольких недель), чтобы поймать исправления.
* Токены API — в секрет-хранилище, лимиты запросов — через очередь с ретраями и экспоненциальной задержкой.

## Подключение новых модулей без переработки основы

* Модули не меняют таблицы ядра, а добавляют свои (например, `purchase_orders` модуля закупок ссылается на `products` и при приёмке создаёт `purchases`).
* Ядро даёт стабильное REST API и события (`sale.upserted`, `purchase.created`, `fifo.recalculated`) через очередь/outbox. Модуль уведомлений, планирования закупок или агент-ассистент подписывается на события и читает данные через API — без прямых запросов в чужие таблицы.
* Отчёты строятся по `ledger_entries` и `fifo_allocations`; новый вид расходов — это новое значение `account`, а не новая колонка.
* Ассистенты и агенты работают через то же API с правами только на чтение и на создание черновиков операций, которые подтверждает человек.

## Обоснование решений в прототипе

| Решение | Почему |
|---|---|
| Python stdlib + SQLite, без фреймворков | Запуск одной командой без установки зависимостей; для прототипа достаточно. В продуктиве — FastAPI + PostgreSQL, схема переносится почти без изменений. |
| Полный пересчёт FIFO после каждого изменения | Простая и гарантированно корректная модель при изменениях задним числом. В продуктиве — пересчёт по товару с даты изменения. |
| Продажа не может списать партию, поступившую позже даты продажи | Иначе себестоимость прошлых периодов зависела бы от будущих закупок. Недостаток остатка — ошибка, операция откатывается. |
| Расходы привязаны к продаже | Так сформулировано в задании; позволяет считать прибыль каждой продажи. Расходы без продажи (хранение, штрафы) — в целевой схеме через `ledger_entries`. |
| Отчёт — один SQL-запрос (`sql/pnl_by_product_marketplace.sql`) | Разрезы «по товарам», «по площадкам» и итоги агрегируются из его строк, поэтому цифры во всех блоках гарантированно сходятся. |
| Деньги в копейках (INTEGER) | Без ошибок округления float. |
