
import sqlglot
from sqlglot import exp

sql = """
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

query = sqlglot.parse_one(sql, read="postgres")

print("\nDIVISION:")
for node in query.find_all(exp.Div):
    print(node)

print("\nNULLIF:")
for node in query.find_all(exp.Nullif):
    print(node)

print("\nFILTER CONDITIONS:")
for node in query.find_all(exp.Filter):
    print(node)

print("\nGROUP BY:")
print(query.args.get("group"))

print("\nORDER BY:")
print(query.args.get("order"))

print("\nGROUP BY EXPRESSION DETAILS:")
group = query.args.get("group")

for item in group.expressions:
    print("Expression type:", type(item).__name__)
    print("Expression SQL:", item.sql(dialect="postgres"))

    for child in item.walk():
        print("  ", type(child).__name__, ":", child.sql(dialect="postgres"))


print("\nDIVISION EXPRESSION DETAILS:")
for division in query.find_all(exp.Div):
    print("Numerator type:", type(division.this).__name__)
    print("Numerator SQL:", division.this.sql(dialect="postgres"))

    print("Denominator type:", type(division.expression).__name__)
    print("Denominator SQL:", division.expression.sql(dialect="postgres"))

    print("\nNumerator components:")
    for child in division.this.walk():
        print("  ", type(child).__name__, ":", child.sql(dialect="postgres"))