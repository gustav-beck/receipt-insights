-- Every purchased article together with its place in the catalog, so queries
-- don't have to repeat these joins. A view stores only the query, no data: it
-- always shows the current catalog.
--
-- Receipt names that aren't in catalog/products.csv yet still show up: as their
-- own product, in the group and category "Unsortiert".
CREATE VIEW product_items AS
SELECT i.*,
       coalesce(n.product, i.name)              AS product,
       coalesce(p.product_group, 'Unsortiert')  AS product_group,
       coalesce(g.category, 'Unsortiert')       AS category
FROM receipt_items i
LEFT JOIN product_names n  ON n.receipt_name = i.name
LEFT JOIN products p       ON p.name = n.product
LEFT JOIN product_groups g ON g.name = p.product_group
WHERE i.kind = 'article';
