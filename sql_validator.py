import csv
import re
from functools import lru_cache
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope


PROJECT_DIR = Path(__file__).parent
MAKE_COUNTS_PATH = PROJECT_DIR / "config" / "vehicle_makes_counts.csv"

ALLOWED_TABLES = {"registry.registrations"}

# Every color word the question may use, mapped to the full set of
# color codes that must be filtered together. Shared with ask_database.py.
COLOR_VARIANTS = {
    "black": ["BK", "LT BK", "DK BK"],
    "blue": ["BL", "LT BL", "DK BL"],
    "brown": ["BR", "LT BR", "DK BR"],
    "gold": ["GL", "LT GL", "DK GL"],
    "green": ["GR", "LT GR", "DK GR"],
    "gray": ["GY", "LT GY", "DK GY"],
    "grey": ["GY", "LT GY", "DK GY"],
    "maroon": ["MR", "LT MR", "DK MR"],
    "orange": ["OR", "LT OR", "DK OR"],
    "pink": ["PK", "LT PK", "DK PK"],
    "purple": ["PR", "LT PR", "DK PR"],
    "red": ["RD", "LT RD", "DK RD"],
    "tan": ["TN", "LT TN", "DK TN"],
    "white": ["WH", "LT WH", "DK WH"],
    "yellow": ["YW", "LT YW", "DK YW"],
}


@lru_cache(maxsize=1)
def load_valid_makes():
    """
    Return the set of raw make values that exist in the database,
    taken from the make counts file (about 7,600 values).
    """
    with MAKE_COUNTS_PATH.open(newline="", encoding="utf-8") as file:
        return frozenset(row["make"].strip() for row in csv.DictReader(file))


def column_literal_values(query, column_name):
    """
    Collect string literals compared to a column with = or IN.
    Example: color = 'YW' or color IN ('YW', 'LT YW').
    """
    values = set()

    for node in query.find_all(exp.EQ, exp.In):
        if not (
            isinstance(node.this, exp.Column)
            and node.this.name.lower() == column_name
        ):
            continue

        if isinstance(node, exp.In):
            items = node.expressions
        else:
            items = [node.expression]

        for item in items:
            if isinstance(item, exp.Literal) and item.is_string:
                values.add(item.this)

    return values

def extract_date_literal(expression):
    """
    Extract a date string from a SQLGlot expression,
    including DATE literals represented as CAST expressions.
    """

    if isinstance(expression, exp.Cast):
        expression = expression.this

    if isinstance(expression, exp.Literal) and expression.is_string:
        return expression.this

    return None


def has_date_range(query, start_date, end_date):
    """
    Check whether a query contains both required date boundaries
    on reg_expiration_date.
    """

    lower_found = False
    upper_found = False

    for node in query.walk():
        if not isinstance(node, (exp.GTE, exp.LT)):
            continue

        if not isinstance(node.this, exp.Column):
            continue

        if node.this.name.lower() != "reg_expiration_date":
            continue

        date_value = extract_date_literal(node.expression)

        if isinstance(node, exp.GTE) and date_value == start_date:
            lower_found = True

        if isinstance(node, exp.LT) and date_value == end_date:
            upper_found = True

    return lower_found and upper_found


def condition_has_date_range(condition, start_date, end_date):
    """
    Check whether one condition contains both date boundaries
    on reg_expiration_date.
    """

    lower_found = False
    upper_found = False

    for node in condition.walk():
        if not isinstance(node, (exp.GTE, exp.LT)):
            continue

        if not isinstance(node.this, exp.Column):
            continue

        if node.this.name.lower() != "reg_expiration_date":
            continue

        date_value = extract_date_literal(node.expression)

        if isinstance(node, exp.GTE) and date_value == start_date:
            lower_found = True

        if isinstance(node, exp.LT) and date_value == end_date:
            upper_found = True

    return lower_found and upper_found



def validate_date_intent(question, query):
    """
    Reject reg_valid_date when the question asks about expiration
    dates only and does not ask about registration validity.
    """

    question_lower = question.lower()

    asks_about_expiration = re.search(
        r"\b(expir(?:e|es|ed|ation|ations|ing))\b",
        question_lower
    )

    asks_about_validity = re.search(
        r"\b(valid|validity|registration date)\b",
        question_lower
    )

    if asks_about_expiration and not asks_about_validity:
        for column in query.find_all(exp.Column):
            if column.name.lower() == "reg_valid_date":
                raise ValueError(
                    "Query uses reg_valid_date, but the question "
                    "asks about expiration dates only."
                )


def validate_monthly_numerator(query, year, month):
    """
    Verify that a monthly percentage numerator counts
    only the requested calendar month.

    Supports:
      - COUNT(*) FILTER (WHERE ...)
      - SUM(CASE WHEN ... THEN 1 ELSE 0 END)
    """

    expected_start = f"{year}-{month:02d}-01"

    if month == 12:
        expected_end = f"{year + 1}-01-01"
    else:
        expected_end = f"{year}-{month + 1:02d}-01"

    conditions = []

    # Pattern 1: COUNT(*) FILTER (WHERE ...)
    for filter_node in query.find_all(exp.Filter):
        where_node = filter_node.args.get("expression")

        if isinstance(where_node, exp.Where):
            conditions.append(where_node.this)

    # Pattern 2: SUM(CASE WHEN ... THEN ...)
    for sum_node in query.find_all(exp.Sum):
        case_node = sum_node.find(exp.Case)

        if case_node and case_node.args.get("ifs"):
            conditions.append(case_node.args["ifs"][0].this)

    # Check whether any numerator condition has the expected boundaries.
    for condition in conditions:
        dates = {
            extract_date_literal(node.expression)
            for node in condition.walk()
            if isinstance(node, (exp.GTE, exp.GT, exp.LT, exp.LTE))
            and isinstance(node.this, exp.Column)
            and node.this.name.lower() == "reg_expiration_date"
        }

        if expected_start in dates and expected_end in dates:
            return True

    raise ValueError(
        f"Percentage numerator must cover only "
        f"{year}-{month:02d}."
    )


def validate_year_over_year_monthly(question, query):
    """
    Validate month-by-month comparisons between two calendar years.

    Checks:
      - Both years have monthly count filters.
      - GROUP BY uses calendar month.
      - Outer WHERE restricts the comparison period.
      - Percentage formula is (later - earlier) / earlier * 100.
      - NULLIF protects the earlier-year denominator.
    """

    years = sorted({
        int(year)
        for year in re.findall(r"\b(20\d{2})\b", question)
    })

    if len(years) < 2:
        raise ValueError(
            "Year-over-year comparison requires two years."
        )

    earlier_year, later_year = years[0], years[1]

    earlier_start = f"{earlier_year}-01-01"
    earlier_end = f"{earlier_year + 1}-01-01"
    later_start = f"{later_year}-01-01"
    later_end = f"{later_year + 1}-01-01"

    # 1. Verify GROUP BY EXTRACT(MONTH FROM reg_expiration_date).
    group = query.args.get("group")

    month_group_found = False

    if group:
        for expression in group.expressions:
            if (
                isinstance(expression, exp.Extract)
                and isinstance(expression.this, exp.Var)
                and expression.this.name.upper() == "MONTH"
                and isinstance(expression.expression, exp.Column)
                and expression.expression.name.lower()
                == "reg_expiration_date"
            ):
                month_group_found = True

    if not month_group_found:
        raise ValueError(
            "Year-over-year comparison must group by "
            "EXTRACT(MONTH FROM reg_expiration_date)."
        )

    # 2. Verify the outer WHERE covers both years.
    outer_where = query.args.get("where")

    if not outer_where or not (
        has_date_range(
            outer_where,
            earlier_start,
            later_end
        )
    ):
        raise ValueError(
            "Comparison query must restrict its outer date range "
            f"to {earlier_year} through {later_year}."
        )

    # 3. Collect date ranges from COUNT(*) FILTER conditions.
    filter_ranges = []

    for filter_node in query.find_all(exp.Filter):
        where_node = filter_node.args.get("expression")

        if not isinstance(where_node, exp.Where):
            continue

        condition = where_node.this

        if condition_has_date_range(
            condition,
            earlier_start,
            earlier_end
        ):
            filter_ranges.append(earlier_year)

        if condition_has_date_range(
            condition,
            later_start,
            later_end
        ):
            filter_ranges.append(later_year)

    if earlier_year not in filter_ranges:
        raise ValueError(
            f"Missing monthly count filter for {earlier_year}."
        )

    if later_year not in filter_ranges:
        raise ValueError(
            f"Missing monthly count filter for {later_year}."
        )

    # 4. Find the percentage division.
    divisions = list(query.find_all(exp.Div))

    if len(divisions) != 1:
        raise ValueError(
            "Monthly comparison must contain exactly one "
            "percentage division."
        )

    division = divisions[0]
    denominator = division.expression

    # 5. Verify NULLIF protects the earlier-year count.
    if not isinstance(denominator, exp.Nullif):
        raise ValueError(
            f"Percentage denominator must use "
            f"NULLIF for {earlier_year}."
        )

    denominator_filters = list(
        denominator.this.find_all(exp.Filter)
    )

    denominator_correct = any(
        isinstance(node.args.get("expression"), exp.Where)
        and condition_has_date_range(
            node.args["expression"].this,
            earlier_start,
            earlier_end
        )
        for node in denominator_filters
    )

    if not denominator_correct:
        raise ValueError(
            f"NULLIF must protect the {earlier_year} count."
        )

    # 6. Verify the subtraction direction:
    # later year minus earlier year.
    subtraction = next(
        (
            node
            for node in division.this.walk()
            if isinstance(node, exp.Sub)
        ),
        None
    )

    if subtraction is None:
        raise ValueError(
            "Percentage change must subtract the earlier-year "
            "count from the later-year count."
        )

    left_filters = list(
        subtraction.this.find_all(exp.Filter)
    )

    right_filters = list(
        subtraction.expression.find_all(exp.Filter)
    )

    left_is_later = any(
        isinstance(node.args.get("expression"), exp.Where)
        and condition_has_date_range(
            node.args["expression"].this,
            later_start,
            later_end
        )
        for node in left_filters
    )

    right_is_earlier = any(
        isinstance(node.args.get("expression"), exp.Where)
        and condition_has_date_range(
            node.args["expression"].this,
            earlier_start,
            earlier_end
        )
        for node in right_filters
    )

    if not left_is_later or not right_is_earlier:
        raise ValueError(
            "Percentage change must use "
            "(later year count - earlier year count) "
            "/ earlier year count."
        )

    return True


def validate_percentage_division(query):
    """
    Every division in a percentage query must protect its
    denominator with NULLIF(denominator, 0).
    """

    divisions = list(query.find_all(exp.Div))

    if not divisions:
        raise ValueError(
            "Percentage query must contain a division calculation."
        )

    for division in divisions:
        denominator = division.expression

        protected = False

        for nullif_node in denominator.find_all(exp.Nullif):
            zero_argument = nullif_node.expression

            if (
                isinstance(zero_argument, exp.Literal)
                and not zero_argument.is_string
                and re.fullmatch(
                    r"0+(?:\.0+)?",
                    zero_argument.this
                )
            ):
                protected = True
                break

        if not protected:
            raise ValueError(
                "Percentage division must use "
                "NULLIF(denominator, 0) to prevent division by zero."
            )


def validate_no_nested_aggregates(query):
    """
    Reject nested aggregate functions at the same query level.
    Examples: SUM(COUNT(*)), AVG(SUM(amount)).
    """

    aggregate_types = (
        exp.Count,
        exp.Sum,
        exp.Avg,
        exp.Min,
        exp.Max,
    )

    for aggregate in query.find_all(*aggregate_types):
        for node in aggregate.walk():
            if node is aggregate:
                continue

            if isinstance(node, aggregate_types):
                raise ValueError(
                    "Nested aggregate functions are not allowed. "
                    "For example, SUM(COUNT(*)) is invalid."
                )

    return True


def validate_group_by(query):
    """
    Reject a SELECT that mixes aggregate and plain column projections
    without a GROUP BY, e.g. SELECT r.county, COUNT(*) FROM ...
    PostgreSQL rejects this at execution time; catch it earlier.
    """
    if query.args.get("group"):
        return True

    projections = query.expressions

    has_aggregate = any(
        projection.find(exp.AggFunc) is not None
        for projection in projections
    )

    if not has_aggregate:
        return True

    for projection in projections:
        if projection.find(exp.AggFunc) is None and projection.find(exp.Column):
            raise ValueError(
                f"Column {projection.sql(dialect='postgres')} must be "
                "aggregated or listed in GROUP BY."
            )

    return True


def validate_make_values(query):
    """
    Every make literal must be a raw make value that exists in the
    database. Example: 'TOYOT' is valid; 'TOYOTA' is not.
    """
    valid_makes = load_valid_makes()

    for value in column_literal_values(query, "make"):
        if value not in valid_makes:
            raise ValueError(
                f"Make value '{value}' does not exist in the database. "
                "Use the raw make codes from the manufacturer reference."
            )

    return True


def validate_color_codes(question, query):
    """
    When the question names a color, the query must filter on the full
    code family for that color (for example, yellow must include YW,
    LT YW, and DK YW).
    """
    question_lower = question.lower()
    used_colors = column_literal_values(query, "color")

    for color, codes in COLOR_VARIANTS.items():
        if not re.search(rf"\b{color}\b", question_lower):
            continue

        if not set(codes) <= used_colors:
            raise ValueError(
                f"The question asks about {color} vehicles. The color "
                f"filter must include all of these codes: {', '.join(codes)}."
            )

    return True


def validate_sql(sql):
    """
    While the user role should have limited to READ (SELECT) access only, this
    will serve as last line of defense if your LLM acts up and generate
    SQLs that may alter the db records or look into unauthorized tables. 
    """
    statements = sqlglot.parse(sql, read="postgres")

    if len(statements) != 1:
        raise ValueError("Only one SQL statement is allowed.")

    forbidden_operations = (
        exp.Insert,
        exp.Update,
        exp.Delete,
        exp.Create,
        exp.Drop,
        exp.Alter,
    )

    query = statements[0]
    for operation in query.walk():
        if isinstance(operation, forbidden_operations):
            raise ValueError(
                f"Data-changing operation not allowed: "
                f"{type(operation).__name__.upper()}"
            )

    if not isinstance(query, exp.Select):
        raise ValueError("Only SELECT queries are allowed.")

    validate_no_nested_aggregates(query)
    validate_group_by(query)

    for scope in traverse_scope(query):
        for _, (node, source) in scope.selected_sources.items():

            # A Scope represents a CTE or subquery.
            # An exp.Table represents a physical database table.
            if isinstance(source, exp.Table) and isinstance(node, exp.Table):
                table_name = node.name.lower()
                schema_name = node.db.lower() if node.db else ""
                full_name = f"{schema_name}.{table_name}"

                if full_name not in ALLOWED_TABLES:
                    raise ValueError(f"Table not allowed: {full_name}")

    return True


def validate_business_rules(question, sql):
    """
    Validate business rules for generated SQL.
    """

    question_lower = question.lower()

    statements = sqlglot.parse(sql, read="postgres")
    query = statements[0]

    validate_date_intent(question, query)
    validate_color_codes(question, query)
    validate_make_values(query)

    if not re.search(r"\b(percent|percentage|%)\b", question_lower):
        return True

    year_match = re.search(r"\b(20\d{2})\b", question_lower)

    if not year_match:
        return True

    year = int(year_match.group(1))

    if not isinstance(query, exp.Select):
        raise ValueError("Percentage queries must use SELECT.")

    validate_percentage_division(query)

    # Detect month-by-month year-over-year comparisons.
    is_monthly_comparison = (
        re.search(r"\b(each month|monthly|month by month)\b", question_lower)
        and re.search(r"\b(compare|comparison|versus|vs\.?|against)\b", question_lower)
    )

    if is_monthly_comparison:
        validate_year_over_year_monthly(question, query)
        return True

    # Identify the requested month, if one was specified.
    import calendar

    requested_month = None

    for month_number in range(1, 13):
        month_name = calendar.month_name[month_number].lower()
        abbreviated_name = calendar.month_abbr[month_number].lower()

        if re.search(rf"\b{month_name}\b", question_lower):
            requested_month = month_number
            break

        if re.search(rf"\b{abbreviated_name}\b", question_lower):
            requested_month = month_number
            break

    # Monthly percentage: validate numerator and denominator separately.
    if requested_month is not None:

        if requested_month == 12:
            month_end = f"{year + 1}-01-01"
        else:
            month_end = f"{year}-{requested_month + 1:02d}-01"

        month_start = f"{year}-{requested_month:02d}-01"

        year_start = f"{year}-01-01"
        year_end = f"{year + 1}-01-01"

        # Pattern 1: Numerator and denominator use FILTER clauses
        # directly in the main SELECT.
        filter_conditions = []

        for filter_node in query.find_all(exp.Filter):
            where_node = filter_node.args.get("expression")

            if isinstance(where_node, exp.Where):
                filter_conditions.append(where_node.this)

        numerator_found = any(
            condition_has_date_range(
                condition,
                month_start,
                month_end
            )
            for condition in filter_conditions
        )

        denominator_found = any(
            condition_has_date_range(
                condition,
                year_start,
                year_end
            )
            for condition in filter_conditions
        )

        if numerator_found and denominator_found:
            return True

        # Pattern 1: Main query uses an outer WHERE
        # to restrict the denominator to the requested year.
        outer_where = query.args.get("where")

        if outer_where and has_date_range(
            outer_where,
            year_start,
            year_end
        ):
            validate_monthly_numerator(
                query,
                year,
                requested_month
            )
            return True

        # Pattern 2: Separate numerator and denominator subqueries.
        numerator_found = False
        denominator_found = False

        for subquery in query.find_all(exp.Subquery):
            inner_query = subquery.this

            if not isinstance(inner_query, exp.Select):
                continue

            if has_date_range(
                inner_query,
                month_start,
                month_end
            ):
                numerator_found = True

            if has_date_range(
                inner_query,
                year_start,
                year_end
            ):
                denominator_found = True

        if not numerator_found:
            raise ValueError(
                f"Percentage numerator must cover only "
                f"{year}-{requested_month:02d}."
            )

        if not denominator_found:
            raise ValueError(
                f"Percentage denominator must cover calendar year {year}."
            )

        return True

    # Annual percentage: require the year range in the query.
    year_start = f"{year}-01-01"
    year_end = f"{year + 1}-01-01"

    if not has_date_range(query, year_start, year_end):
        raise ValueError(
            f"Percentage query must restrict its population "
            f"to calendar year {year}."
        )

    return True


def enforce_row_limit(sql, max_rows=500):
    """
    Last line of defense in case your LLM acts up and generates queries that fetches
    LOTS of records...
    """
    statements = sqlglot.parse(sql, read="postgres")

    if len(statements) != 1:
        raise ValueError("Only one SQL statement is allowed.")

    query = statements[0]

    if not isinstance(query, exp.Select):
        raise ValueError("Only SELECT queries are allowed.")

    existing_limit = query.args.get("limit")

    if existing_limit:
        limit_expression = existing_limit.expression

        if isinstance(limit_expression, exp.Literal) and not limit_expression.is_string:
            try:
                current_limit = int(limit_expression.this)

                if current_limit <= max_rows:
                    return query.sql(dialect="postgres")

            except ValueError:
                pass

    query.set(
        "limit",
        exp.Limit(expression=exp.Literal.number(max_rows))
    )

    return query.sql(dialect="postgres")