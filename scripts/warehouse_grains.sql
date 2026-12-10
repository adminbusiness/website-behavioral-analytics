-- DuckDB, evaluated against the staged raw event table. Cardinality without materializing a cross product.
WITH sizes AS (
    SELECT len(event_params) AS p, len(items) AS i, len(user_properties) AS u
    FROM raw
)
SELECT count(*) AS event_rows,
       countif(p IS NULL) AS null_params, countif(p = 0) AS empty_params,
       countif(i IS NULL) AS null_items, countif(i = 0) AS empty_items,
       countif(u IS NULL) AS null_properties, countif(u = 0) AS empty_properties,
       sum(p) AS parameter_elements, sum(i) AS item_lines, sum(u) AS property_elements,
       sum(coalesce(p, 0) * coalesce(i, 0)) AS inner_param_item_rows,
       sum(greatest(1, p) * greatest(1, i)) AS outer_param_item_rows
FROM sizes
