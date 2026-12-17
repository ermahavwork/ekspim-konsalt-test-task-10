-- Отчёт о прибыли по товарам и площадкам за период.
-- Параметры: :date_from, :date_to ('YYYY-MM-DD', включительно). Суммы в копейках.
WITH period_sales AS (
    SELECT id, product_id, marketplace, qty, qty * unit_price AS revenue
    FROM sales
    WHERE date BETWEEN :date_from AND :date_to
),
cogs AS (
    SELECT sale_id, SUM(cost) AS cogs FROM fifo_allocations GROUP BY sale_id
),
exp AS (
    SELECT sale_id,
           SUM(amount) AS total,
           SUM(CASE WHEN type = 'commission' THEN amount ELSE 0 END) AS commission,
           SUM(CASE WHEN type = 'logistics'  THEN amount ELSE 0 END) AS logistics,
           SUM(CASE WHEN type = 'ads'        THEN amount ELSE 0 END) AS ads
    FROM expenses GROUP BY sale_id
)
SELECT p.name                         AS product,
       m.name                         AS marketplace,
       COUNT(*)                       AS sales_count,
       SUM(s.qty)                     AS qty,
       SUM(s.revenue)                 AS revenue,
       SUM(COALESCE(c.cogs, 0))       AS cogs,
       SUM(COALESCE(e.commission, 0)) AS commission,
       SUM(COALESCE(e.logistics, 0))  AS logistics,
       SUM(COALESCE(e.ads, 0))        AS ads,
       SUM(COALESCE(e.total, 0))      AS expenses,
       SUM(s.revenue - COALESCE(c.cogs, 0) - COALESCE(e.total, 0)) AS profit
FROM period_sales s
JOIN products p     ON p.id = s.product_id
JOIN marketplaces m ON m.code = s.marketplace
LEFT JOIN cogs c    ON c.sale_id = s.id
LEFT JOIN exp e     ON e.sale_id = s.id
GROUP BY p.name, m.name
ORDER BY profit DESC;
