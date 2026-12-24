from sql_validator import validate_sql, enforce_row_limit
from sqlglot import exp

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
    ("Valid aggregate test", "SELECT COUNT(*) FROM registry.registrations;"),
    ("Nested aggregate test", "SELECT SUM(COUNT(*)) FROM registry.registrations GROUP BY make;"),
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

print("\n--- PERCENTAGE QUERY TESTS ---")

correct_percentage_sql = """
SELECT
    ROUND(
        100.0 * COUNT(*) FILTER (
            WHERE reg_expiration_date >= DATE '2027-04-01'
              AND reg_expiration_date < DATE '2027-05-01'
        ) / NULLIF(COUNT(*), 0),
        2
    ) AS april_percentage
FROM registry.registrations
WHERE record_type = 'VEH'
  AND reg_expiration_date >= DATE '2027-01-01'
  AND reg_expiration_date < DATE '2028-01-01';
"""

incorrect_percentage_sql = """
SELECT
    SUM(CASE
        WHEN reg_expiration_date >= '2027-04-01'
         AND reg_expiration_date < '2028-04-01'
        THEN 1 ELSE 0
    END) * 100.0 / COUNT(*) AS percentage
FROM registry.registrations
WHERE record_type = 'VEH';
"""

wrong_numerator_sql = """
SELECT
    SUM(CASE
        WHEN reg_expiration_date >= DATE '2027-04-01'
         AND reg_expiration_date < DATE '2028-04-01'
        THEN 1 ELSE 0
    END) * 100.0 / NULLIF(COUNT(*), 0) AS percentage
FROM registry.registrations
WHERE record_type = 'VEH'
  AND reg_expiration_date >= DATE '2027-01-01'
  AND reg_expiration_date < DATE '2028-01-01';
"""

for description, sql in [
    ("Correct April percentage", correct_percentage_sql),
    ("Incorrect April percentage", incorrect_percentage_sql),
]:
    try:
        validate_sql(sql)
        print(f"{description}: SQL structure PASSED")
    except Exception as e:
        print(f"{description}: REJECTED — {e}")

# #######################################
from sql_validator import validate_business_rules

print("\n--- BUSINESS RULE TESTS ---")

question = (
    "What percentage of vehicle registrations "
    "expiring in 2027 expire in April?"
)

for description, sql in [
    ("Correct percentage query", correct_percentage_sql),
    ("Incorrect percentage query", incorrect_percentage_sql),
    ("Wrong numerator date range", wrong_numerator_sql),
]:
    try:
        validate_business_rules(question, sql)
        print(f"{description}: PASSED")
    except Exception as e:
        print(f"{description}: REJECTED — {e}")

# ###############################################
import sqlglot

parsed = sqlglot.parse_one(
    wrong_numerator_sql,
    read="postgres"
)

print("\n--- SQL STRUCTURE INSPECTION, diagnostic ---")

for node in parsed.walk():
    if isinstance(node, (exp.Sum, exp.Case, exp.Where, exp.GTE, exp.LT)):
        print(type(node).__name__, ":", node.sql())

print("\n--- CASE CONDITION INSPECTION ---")

case_node = parsed.find(exp.Case)

if case_node:
    condition = case_node.args.get("ifs")[0].this
    print(condition)
    print(condition.dump())


from sql_validator import extract_date_literal

print("\n--- DATE EXTRACTION TEST ---")

case_node = parsed.find(exp.Case)
condition = case_node.args["ifs"][0].this

for comparison in condition.walk():
    if isinstance(comparison, (exp.GTE, exp.LT)):
        date_value = extract_date_literal(comparison.expression)
        print(type(comparison).__name__, "->", date_value)

# ###################################
from sql_validator import validate_monthly_numerator

print("\n--- MONTHLY NUMERATOR TESTS ---")

for description, sql in [
    ("Correct April numerator", correct_percentage_sql),
    ("Wrong April numerator", wrong_numerator_sql),
]:
    try:
        parsed_query = sqlglot.parse_one(sql, read="postgres")
        validate_monthly_numerator(parsed_query, 2027, 4)
        print(f"{description}: PASSED")
    except Exception as e:
        print(f"{description}: REJECTED — {e}")

# #########################################################
print("\n--- INTEGRATED BUSINESS RULE TESTS ---")

for description, sql in [
    ("Correct April percentage", correct_percentage_sql),
    ("Wrong April numerator", wrong_numerator_sql),
]:
    try:
        validate_business_rules(question, sql)
        print(f"{description}: PASSED")
    except Exception as e:
        print(f"{description}: REJECTED — {e}")



from sql_validator import validate_business_rules

# Should PASS: expiration date only
sql_correct = """
SELECT COUNT(*)
FROM registry.registrations
WHERE record_type = 'VEH'
AND reg_expiration_date >= DATE '2027-01-01'
AND reg_expiration_date < DATE '2028-01-01';
"""

# Should FAIL: invented registration-validity condition
sql_incorrect = """
SELECT COUNT(*)
FROM registry.registrations
WHERE record_type = 'VEH'
AND reg_valid_date < DATE '2027-01-01'
AND reg_expiration_date >= DATE '2027-01-01'
AND reg_expiration_date < DATE '2028-01-01';
"""

validate_business_rules(
    "How many vehicles expire in 2027?",
    sql_correct
)
print("PASS: expiration-only query accepted")

try:
    validate_business_rules(
        "How many vehicles expire in 2027?",
        sql_incorrect
    )
    print("FAIL: unwanted reg_valid_date was accepted")
except ValueError as error:
    print(f"PASS: unwanted date filter rejected: {error}")


# ##################################

from sql_validator import validate_business_rules

sql_safe = """
SELECT
    COUNT(*) * 100.0 /
    NULLIF(COUNT(*) FILTER (
        WHERE reg_expiration_date >= DATE '2027-01-01'
        AND reg_expiration_date < DATE '2028-01-01'
    ), 0) AS percentage
FROM registry.registrations
WHERE record_type = 'VEH'
AND reg_expiration_date >= DATE '2027-01-01'
AND reg_expiration_date < DATE '2028-01-01';
"""

sql_unsafe = """
SELECT
    NULLIF(
        COUNT(*) * 100.0 /
        COUNT(*) FILTER (
            WHERE reg_expiration_date >= DATE '2027-01-01'
            AND reg_expiration_date < DATE '2028-01-01'
        ),
        0
    ) AS percentage
FROM registry.registrations
WHERE record_type = 'VEH'
AND reg_expiration_date >= DATE '2027-01-01'
AND reg_expiration_date < DATE '2028-01-01';
"""

question = "What is the percentage of registrations in 2027?"

validate_business_rules(question, sql_safe)
print("PASS: protected denominator accepted")

try:
    validate_business_rules(question, sql_unsafe)
    print("FAIL: unprotected denominator was accepted")
except ValueError as error:
    print(f"PASS: unprotected denominator rejected: {error}")

# #####################################################
# Year to Year test
yoy_sql = """
SELECT
    EXTRACT(MONTH FROM reg_expiration_date) AS month_number,
    COUNT(*) FILTER (
        WHERE reg_expiration_date >= DATE '2027-01-01'
          AND reg_expiration_date < DATE '2028-01-01'
    ) AS count_2027,
    COUNT(*) FILTER (
        WHERE reg_expiration_date >= DATE '2028-01-01'
          AND reg_expiration_date < DATE '2029-01-01'
    ) AS count_2028,
    (
        COUNT(*) FILTER (
            WHERE reg_expiration_date >= DATE '2028-01-01'
              AND reg_expiration_date < DATE '2029-01-01'
        )
        -
        COUNT(*) FILTER (
            WHERE reg_expiration_date >= DATE '2027-01-01'
              AND reg_expiration_date < DATE '2028-01-01'
        )
    ) * 100.0
    /
    NULLIF(
        COUNT(*) FILTER (
            WHERE reg_expiration_date >= DATE '2027-01-01'
              AND reg_expiration_date < DATE '2028-01-01'
        ),
        0
    ) AS percentage_change
FROM registry.registrations
WHERE record_type = 'VEH'
  AND reg_expiration_date >= DATE '2027-01-01'
  AND reg_expiration_date < DATE '2029-01-01'
GROUP BY EXTRACT(MONTH FROM reg_expiration_date)
ORDER BY month_number;
"""

validate_sql(yoy_sql)
validate_business_rules(
    "Compare the number of vehicle registrations expiring in each month of 2027 versus the same month in 2028. Show both counts and the percentage change.",
    yoy_sql
)

print("PASS: year-over-year monthly comparison accepted")