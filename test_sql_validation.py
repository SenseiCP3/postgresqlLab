from sql_validator import validate_sql, enforce_row_limit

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

data_changing_cte_sql = """
WITH deleted_rows AS (
    DELETE FROM registry.registrations
    RETURNING *
)
SELECT * FROM deleted_rows;
"""

print("\n--- Tables and Access TESTS ---")
for description, sql in [
    ("SELECT test", valid_sql),
    ("DELETE test", "DELETE FROM registry.registrations;"),
    ("Multiple statements test", "SELECT 1; SELECT 2;"),
    ("Invalid table test", invalid_table_sql),
    ("Nested invalid table test", nested_invalid_sql),
    ("Valid CTE test", valid_cte_sql),
    ("Invalid CTE test", invalid_cte_sql),
    ("DELETE inside CTE test", data_changing_cte_sql),
    ("UPDATE test", "UPDATE registry.registrations SET make = 'TEST';"),
    ("INSERT test", "INSERT INTO registry.registrations (make) VALUES ('TEST');"),
    ("DROP test", "DROP TABLE registry.registrations;"),
    ("ALTER test", "ALTER TABLE registry.registrations ADD COLUMN test_col TEXT;"),
    ("CREATE test", "CREATE TABLE registry.test_table (id INT);"),
]:
    try:
        validate_sql(sql)
        print(f"{description}: PASSED")
    except Exception as e:
        print(f"{description}: REJECTED — {e}")


print("\n--- ROW LIMIT TESTS ---")

for sql in [
    "SELECT * FROM registry.registrations",
    "SELECT * FROM registry.registrations LIMIT 100",
    "SELECT * FROM registry.registrations LIMIT 10000",
]:
    print("\nOriginal SQL:")
    print(sql)

    print("Limited SQL:")
    print(enforce_row_limit(sql))