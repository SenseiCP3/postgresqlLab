import csv
import re
import psycopg

from pathlib import Path
from llm_providers import get_provider
from sql_validator import (
    COLOR_VARIANTS,
    validate_sql,
    enforce_row_limit,
    validate_business_rules,
)
from sqlglot.errors import ParseError


# ==================================================
# CONFIGURATION
# ==================================================

PROJECT_DIR = Path(__file__).parent
CONFIG_DIR = PROJECT_DIR / "config"

# Model backend is chosen via LLM_PROVIDER (ollama | anthropic).
# See llm_providers.py.

DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "vehicle_registry",
    "user": "vehicle_reader",
    "options": "-c default_transaction_read_only=on",
}

STATEMENT_TIMEOUT = "30s"
MAX_ROWS = 500
MAX_EXPLANATION_ROWS = 20

# COLOR_VARIANTS is imported from sql_validator.py.

MAX_SQL_ATTEMPTS = 2


# ==================================================
# CONFIGURATION LOADING
# ==================================================

def load_configuration():
    schema_path = CONFIG_DIR / "vehicle_schema.txt"
    lookup_path = CONFIG_DIR / "vehicle_make_lookup.csv"
    registration_path = CONFIG_DIR / "registration_class_lookup.csv"

    schema = schema_path.read_text(encoding="utf-8")

    with lookup_path.open(
        newline="",
        encoding="utf-8"
    ) as file:
        manufacturer_lookup = list(csv.DictReader(file))

    with registration_path.open(
        newline="",
        encoding="utf-8"
    ) as file:
        registration_lookup = list(csv.DictReader(file))

    return schema, manufacturer_lookup, registration_lookup


# ==================================================
# STRUCTURED CONTEXT RETRIEVAL
# ==================================================

def find_manufacturer_matches(question, lookup):
    question_lower = question.lower()
    matches = []

    for entry in lookup:
        manufacturer = entry["manufacturer"].strip().lower()

        # Allow a plural form, e.g. "toyotas" matches "Toyota".
        if re.search(
            rf"\b{re.escape(manufacturer)}(?:s|es)?\b",
            question_lower
        ):
            matches.append(entry)

    return matches


def find_registration_matches(question, lookup):
    question_lower = question.lower()
    matches = []

    for entry in lookup:
        description = entry["dmv_description"].strip().lower()

        if re.search(
            rf"\b{re.escape(description)}\b",
            question_lower
        ):
            matches.append(entry)

    return matches


def find_color_matches(question):
    question_lower = question.lower()
    matches = {}

    for color, codes in COLOR_VARIANTS.items():
        if re.search(
            rf"\b{re.escape(color)}\b",
            question_lower
        ):
            matches[color] = codes

    return matches


def build_manufacturer_reference(matches):
    if not matches:
        return "No matching manufacturer entries found."

    return "\n".join(
        f"{entry['raw_make']} | {entry['manufacturer']} | "
        f"{entry['confidence']} | {entry['status']}"
        for entry in matches
    )


def build_registration_reference(matches):
    if not matches:
        return "No registration-class descriptions matched."

    lines = []

    for entry in matches:
        lines.append(
            f"{entry['registration_class']}: "
            f"{entry['dmv_description']} "
            f"(application group: {entry['proposed_app_group']} — "
            f"{entry['group_status'].lower()})"
        )

    return "\n".join(lines)


def build_color_reference(matches):
    if not matches:
        return "No matching color entries found."

    return "\n".join(
        f"{color}: {', '.join(codes)}"
        for color, codes in matches.items()
    )


# ==================================================
# PROMPT CONSTRUCTION
# ==================================================

def build_system_prompt(
    schema,
    manufacturer_reference,
    color_reference,
    registration_reference
):
    return f"""
You are an expert PostgreSQL SQL assistant.

Your job is to translate natural-language questions
into valid PostgreSQL SQL queries.

RULES:
1. Generate SELECT queries only.
2. Use ONLY tables and columns in the supplied schema.
3. Always use fully qualified table names.
4. Never invent table names or column names.
5. Do not invent or expand database filter values.
6. Use the business glossary to interpret user terminology.
7. When a user specifies a color, include its exact standard
   code and light/dark variations when supplied.
8. Do not automatically include two-color combinations.
9. Only use color codes listed in the supplied reference.
10. Never generate data-changing statements.
11. Return only SQL without Markdown formatting or explanations.
12. Do not use LIKE, ILIKE, or wildcards for color matching.
13. Use only supplied manufacturer raw_make values.
14. Do not infer additional manufacturer aliases.

SQL STRUCTURE RULES FOR PERCENTAGE QUERIES:
- Generate exactly ONE SELECT statement.
- Never generate multiple SELECT statements separated by semicolons.
- Never put an asterisk (*) in front of a column alias.
- Use valid SQL aliases such as numerator, denominator, and percentage.
- Do not reference aliases from a separate SQL statement.
- Do not filter reg_valid_date when the user asks about
  reg_expiration_date.
- Prefer COUNT(*) FILTER (WHERE ...) for monthly percentages.

PERCENTAGE QUERY RULES:
- For a percentage of registrations expiring in a particular month
  of a particular year, the denominator must include all matching
  registrations expiring within that calendar year.
- The numerator must be a subset of that denominator.
- Use COUNT(*) FILTER (WHERE ...) to calculate the numerator.
- The numerator must use the first day of the requested month
  as an inclusive lower boundary and the first day of the next
  month as an exclusive upper boundary.
- The outer WHERE clause must use the first day of the requested
  year as an inclusive lower boundary and the first day of the
  following year as an exclusive upper boundary.
- Do not add reg_valid_date filters unless the user explicitly
  asks about registration validity dates.
- Do not use EXTRACT(MONTH) alone to define a monthly numerator.

DATABASE-SPECIFIC INFORMATION:
- Table: registry.registrations
- Valid record_type values: VEH, TRL, BOAT, SNOW
- Use record_type = 'VEH' for vehicle queries unless the user
  explicitly requests another record category or all categories.
- Never invent or modify record_type values.
- Only filter by county when the user specifies a county.
- When filtering a calendar year, always use both boundaries:
  start date inclusive and following year's start date exclusive.
- Do not assume Nassau County unless explicitly requested.
- Do not add date filters unless the user explicitly asks for a date, year, period, or time-based condition.
- Do not assume the user means currently valid or active registrations unless explicitly requested.
- Do not add reg_valid_date or reg_expiration_date conditions unless the user asks for validity, expiration, or a date-based analysis.
- For a simple count by registration class, filter only by registration_class, plus the default record_type rule.
- Never invent a date range or infer one from the current date.
- Never confuse record_type, registration_class, and body_type.
  They represent three different classification dimensions.
- When the user asks for motorcycles as a physical vehicle type,
  use body_type = 'MCY'.
- When the user explicitly asks for motorcycle registration classes,
  use registration_class = 'MOT'.
- Do not change the default record_type = 'VEH' for ordinary
  vehicle questions.

YEAR-OVER-YEAR MONTHLY COMPARISON RULES:
- When the user asks to compare each month across two or more
  years, return one row per calendar month.
- Group by EXTRACT(MONTH FROM the requested date column).
- Use conditional aggregation with COUNT(*) FILTER to calculate
  each year's count separately.
- Calculate percentage change for each month independently.
- Do not return annual totals when the user explicitly requests
  month-by-month comparisons.
- Use NULLIF to protect percentage calculations from division
  by zero.
- Sort results by month number in ascending order.

YEAR-OVER-YEAR MONTHLY COMPARISON — STRICT SQL RULES:

- Use COUNT(*) FILTER (...) to calculate each year's monthly count.
- Use ordinary conditional aggregation. Do NOT use window functions.
- NEVER use SUM(COUNT(*)) OVER (...), nested aggregate functions, or PARTITION BY for this comparison.
- Group by EXTRACT(MONTH FROM reg_expiration_date).
- Include one outer WHERE clause restricting the date range from the first year's January 1 (inclusive) through the year after the second year's January 1 (exclusive).
- Include record_type = 'VEH' in the outer WHERE clause.
- Each yearly count must have its own FILTER with the correct calendar-year boundaries.
- Calculate percentage change using this exact mathematical structure:

  (later_year_count - earlier_year_count) * 100.0
  / NULLIF(earlier_year_count, 0)

- NULLIF MUST wrap the earlier-year count, not the numerator, subtraction, or entire percentage calculation.
- Do not reverse the subtraction.
- Repeat the COUNT(*) FILTER expression inside the percentage calculation if necessary. Do not rely on a SELECT alias inside another SELECT expression.
- Return one row per calendar month, ordered by month number ascending.

DATABASE SCHEMA:
{schema}

VEHICLE COLOR REFERENCE:
{color_reference}

MANUFACTURER REFERENCE:
{manufacturer_reference}

REGISTRATION CLASS REFERENCE:
{registration_reference}

"""


# ==================================================
# SQL GENERATION
# ==================================================

def strip_code_fences(text):
    """
    Remove Markdown code fences (```sql ... ```) if a model adds them.
    Plain SQL is returned unchanged.
    """
    text = text.strip()

    match = re.fullmatch(
        r"```[a-zA-Z]*\s*\n?(.*?)\n?```",
        text,
        flags=re.DOTALL,
    )

    return match.group(1).strip() if match else text


def generate_sql(question, system_prompt, provider):
    sql = provider.chat(
        system_prompt,
        question,
        max_tokens=768,
    )

    return strip_code_fences(sql)


def generate_and_execute(question, system_prompt, provider):
    """
    Generate SQL and execute it. If validation rejects the SQL, send the
    rejection reason back to the model and ask for one corrected query.
    Database errors (psycopg) are not retried.
    """
    feedback = None

    for attempt in range(1, MAX_SQL_ATTEMPTS + 1):
        if feedback is None:
            prompt = question
        else:
            prompt = (
                f"{question}\n\n"
                f"Your previous SQL was rejected: {feedback}\n"
                "Return one corrected SELECT statement that fixes this."
            )

        sql = generate_sql(prompt, system_prompt, provider)

        try:
            return execute_sql(sql, question)

        except ValueError as error:
            feedback = str(error)
            print(f"\nAttempt {attempt} rejected: {feedback}")

    raise ValueError(
        f"No valid SQL after {MAX_SQL_ATTEMPTS} attempts. "
        f"Last error: {feedback}"
    )


# ==================================================
# SQL VALIDATION AND DATABASE EXECUTION
# ==================================================

def execute_sql(sql, question):

    print("\nGenerated SQL before validation:")
    print(sql)

    try:
        validate_sql(sql)
        validate_business_rules(question, sql)

    except ParseError as error:
        raise ValueError(
            f"Generated SQL is malformed and could not be parsed: {error}"
        ) from error

    except ValueError as error:
        raise ValueError(
            f"SQL validation failed: {error}"
        ) from error

    sql = enforce_row_limit(sql, max_rows=MAX_ROWS)

    print("\nSQL validation: PASSED")

    print("\nGenerated SQL:")
    print("-" * 50)
    print(sql)
    print("-" * 50)

    print("\nExecuting validated SQL...")

    with psycopg.connect(**DB_CONFIG) as conn:
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute(
                f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"
            )

            cur.execute(sql)

            rows = cur.fetchmany(MAX_ROWS)

            columns = [
                description.name
                for description in cur.description
            ]

            result_data = [
                dict(zip(columns, row))
                for row in rows
            ]

    print("\nQuery Results:")
    print("-" * 50)

    for row in result_data:
        print(row)

    print("-" * 50)

    return sql, result_data


# ==================================================
# RESULT EXPLANATION
# ==================================================

def explain_results(question, result_data, provider):
    """
    Ask the LLM to explain small query results.

    Large result sets are not sent to the LLM.
    They remain available for structured presentation.
    """

    if not result_data:
        return "No matching records were found."

    if len(result_data) > MAX_EXPLANATION_ROWS:
        return None

    system_prompt = """
You are a database results assistant.

Explain database query results in clear, natural English.

RULES:
1. Answer the user's original question using only supplied results.
2. Treat database values as authoritative.
3. Never invent or modify numerical values.
4. Do not claim information that the results do not establish.
5. Keep the answer concise and easy to understand.
6. Do not generate SQL.
"""

    user_prompt = f"""
Original question:
{question}

Database results:
{result_data}

Explain these results concisely.
"""

    return provider.chat(
        system_prompt,
        user_prompt,
        max_tokens=512,
    )


# ==================================================
# MAIN APPLICATION
# ==================================================

def main():
    try:
        provider = get_provider()
        print(f"\nUsing LLM provider: {provider.name} ({provider.model})")

        schema, manufacturer_lookup, registration_lookup = load_configuration()

        question = input(
            "\nWhat would you like to know? "
        ).strip()

        if not question:
            print("Please enter a question.")
            return

        manufacturer_matches = find_manufacturer_matches(
            question,
            manufacturer_lookup
        )

        manufacturer_reference = build_manufacturer_reference(
            manufacturer_matches
        )

        print("\nRetrieved manufacturer context:")
        print(manufacturer_reference)

        color_matches = find_color_matches(question)

        color_reference = build_color_reference(color_matches)

        print("\nRetrieved color context:")
        print(color_reference)

        registration_matches = find_registration_matches(
            question,
            registration_lookup
        )

        registration_reference = build_registration_reference(
            registration_matches
        )

        print("\nRetrieved registration-class context:")
        print(registration_reference)

        system_prompt = build_system_prompt(
            schema,
            manufacturer_reference,
            color_reference,
            registration_reference
        )

        sql, result_data = generate_and_execute(
            question,
            system_prompt,
            provider
        )

        explanation = explain_results(
            question,
            result_data,
            provider
        )

        if explanation is not None:
            print("\nNatural Language Answer:")
            print("-" * 50)
            print(explanation)
            print("-" * 50)

        else:
            print(
                "\nQuery returned more than "
                f"{MAX_EXPLANATION_ROWS} rows."
            )

            print(
                "Skipping LLM explanation. "
                "Results are available for structured presentation."
            )

    except Exception as error:
        print(f"\nApplication error: {error}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()