import unittest

from sql_validator import validate_sql, validate_business_rules
from ask_database import find_manufacturer_matches, load_configuration


QUESTION = "how many yellow toyotas are in zip code 11362"

# The SQL from the failing run: unaggregated county plus wrong color and make.
BAD_GROUP_SQL = """
SELECT r.county, COUNT(*) AS count
FROM registry.registrations AS r
WHERE r.record_type = 'VEH'
  AND r.make = 'TOYOT'
  AND r.color IN ('YW', 'LT YW', 'DK YW')
  AND r.zip = '11362';
"""

# Same query with the make and color filters corrected, but still missing
# the county problem to show the group-by check on its own.
BAD_COLOR_SQL = """
SELECT COUNT(*) AS count
FROM registry.registrations AS r
WHERE r.record_type = 'VEH'
  AND r.make = 'TOYOT'
  AND r.color = 'YW'
  AND r.zip = '11362';
"""

BAD_MAKE_SQL = """
SELECT COUNT(*) AS count
FROM registry.registrations AS r
WHERE r.record_type = 'VEH'
  AND r.make = 'TOYOTA'
  AND r.color IN ('YW', 'LT YW', 'DK YW')
  AND r.zip = '11362';
"""

GOOD_SQL = """
SELECT COUNT(*) AS count
FROM registry.registrations AS r
WHERE r.record_type = 'VEH'
  AND r.make = 'TOYOT'
  AND r.color IN ('YW', 'LT YW', 'DK YW')
  AND r.zip = '11362';
"""

CTE_SQL = """
WITH vehicle_counts AS (
    SELECT make, COUNT(*) AS total
    FROM registry.registrations
    GROUP BY make
)
SELECT *
FROM vehicle_counts;
"""


class GroupByTests(unittest.TestCase):
    def test_rejects_plain_column_mixed_with_count(self):
        with self.assertRaisesRegex(ValueError, "GROUP BY"):
            validate_sql(BAD_GROUP_SQL)

    def test_allows_select_star_over_cte(self):
        self.assertTrue(validate_sql(CTE_SQL))

    def test_allows_count_only(self):
        self.assertTrue(validate_sql(GOOD_SQL))


class ColorTests(unittest.TestCase):
    def test_rejects_yellow_with_only_base_code(self):
        with self.assertRaisesRegex(ValueError, "LT YW"):
            validate_business_rules(QUESTION, BAD_COLOR_SQL)

    def test_accepts_full_yellow_family(self):
        self.assertTrue(validate_business_rules(QUESTION, GOOD_SQL))

    def test_no_color_in_question_means_no_color_rule(self):
        self.assertTrue(validate_business_rules(
            "how many toyotas are in zip code 11362",
            BAD_COLOR_SQL.replace("r.color = 'YW'", "r.zip = '11362'"),
        ))


class MakeTests(unittest.TestCase):
    def test_rejects_make_not_in_database(self):
        with self.assertRaisesRegex(ValueError, "TOYOTA"):
            validate_business_rules(QUESTION, BAD_MAKE_SQL)

    def test_accepts_raw_make_code(self):
        self.assertTrue(validate_business_rules(QUESTION, GOOD_SQL))


class ManufacturerMatchTests(unittest.TestCase):
    def test_plural_question_matches_manufacturer(self):
        schema, manufacturers, registrations = load_configuration()
        matches = find_manufacturer_matches(QUESTION, manufacturers)
        self.assertIn("TOYOT", [m["raw_make"] for m in matches])


if __name__ == "__main__":
    unittest.main()
