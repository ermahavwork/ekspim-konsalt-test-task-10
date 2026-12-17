-- Остатки по партиям на дату :date_to: поступило до даты минус списано FIFO продажами до даты.
SELECT pu.id AS purchase_id, pu.date, p.name AS product, pu.qty, pu.unit_cost,
       pu.qty - COALESCE(SUM(a.qty), 0) AS remaining,
       (pu.qty - COALESCE(SUM(a.qty), 0)) * pu.unit_cost AS value
FROM purchases pu
JOIN products p ON p.id = pu.product_id
LEFT JOIN fifo_allocations a ON a.purchase_id = pu.id
     AND a.sale_id IN (SELECT id FROM sales WHERE date <= :date_to)
WHERE pu.date <= :date_to
GROUP BY pu.id
ORDER BY p.name, pu.date, pu.id;
