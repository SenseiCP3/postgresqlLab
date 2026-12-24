
from sql_validator import validate_sql


valid_sql = """
SELECT make, COUNT(*)
FROM registry.registrations
WHERE county = 'NASSAU'
GROUP BY make;
"""

invalid_table_sql = """
SELECT * FROM public.users;
"""

nested_invalid_sql = """
SELECT *
FROM (
    SELECT make
    FROM public.users
) AS x;
"""

valid_cte_sql = """
WITH vehicle_counts AS (
    SELECT make, COUNT(*) AS total
    FROM registry.registrations
    GROUP BY make
)
SELECT *
FROM vehicle_counts;
"""

invalid_cte_sql = """
WITH secret_data AS (
    SELECT *
    FROM public.secret_table
)
SELECT *
FROM secret_data;
"""

for description, sql in [
    ("SELECT test", valid_sql),
    ("DELETE test", "DELETE FROM registry.registrations;"),
    ("Multiple statements test", "SELECT 1; SELECT 2;"),
    ("Invalid table test", invalid_table_sql),
    ("Nested invalid table test", nested_invalid_sql),
    ("Valid CTE test", valid_cte_sql),
    ("Invalid CTE test", invalid_cte_sql),
]:
    try:
        validate_sql(sql)
        print(f"{description}: PASSED")
    except Exception as e:
        print(f"{description}: REJECTED — {e}")
