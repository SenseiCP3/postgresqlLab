import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope


ALLOWED_TABLES = {"registry.registrations"}


def validate_sql(sql):
    statements = sqlglot.parse(sql, read="postgres")

    if len(statements) != 1:
        raise ValueError("Only one SQL statement is allowed.")

    query = statements[0]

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