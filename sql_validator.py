import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope


ALLOWED_TABLES = {"registry.registrations"}

"""
While the user role should have limited to READ (SELECT) access only, this
will serve as last line of defense if your LLM acts up and generate
SQLs that may alter the db records or look into unauthorized tables. 
"""
def validate_sql(sql):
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

"""
Last line of defense in case your LLM acts up and generates queries that fetches
LOTS of records...
"""
def enforce_row_limit(sql, max_rows=500):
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