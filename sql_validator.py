import re
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope


ALLOWED_TABLES = {"registry.registrations"}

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
    Validate basic business rules for percentage questions.
    """

    question_lower = question.lower()

    if not re.search(r"\b(percent|percentage|%)\b", question_lower):
        return True

    year_match = re.search(r"\b(20\d{2})\b", question_lower)

    if not year_match:
        return True

    year = int(year_match.group(1))

    statements = sqlglot.parse(sql, read="postgres")
    query = statements[0]

    if not isinstance(query, exp.Select):
        raise ValueError("Percentage queries must use SELECT.")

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