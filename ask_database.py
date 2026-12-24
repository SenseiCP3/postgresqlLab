
import psycopg
import requests
from pathlib import Path
from sql_validator import validate_sql, enforce_row_limit

# --------------------------------------------------
# Load database configuration and business glossary
# --------------------------------------------------

config_dir = Path(__file__).parent / "config"

schema = (config_dir / "vehicle_schema.txt").read_text(
    encoding="utf-8"
)

color_reference = (config_dir / "color_codes.txt").read_text(
    encoding="utf-8"
)

# --------------------------------------------------
# Get question from user
# --------------------------------------------------

question = input("\nWhat would you like to know? ")

# --------------------------------------------------
# Ollama API configuration
# --------------------------------------------------

url = "http://localhost:11434/api/chat"

payload = {
    "model": "qwen3.5:4b",
    "messages": [
        {
            "role": "system",
            "content": f"""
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
7. When a user specifies a color, include:
   - The exact standard color code.
   - Also include light and dark variations, when those codes exist
     in the color reference.
   - Do not automatically include two-color combinations unless
     the user explicitly asks for combinations.
   - Only use color codes listed in the supplied color reference.
   - color combinations may separate the color codes with '/' or a ' '.
8. For multiple colors, use the corresponding stored combination
   when the user asks for that combination.
9. Never generate INSERT, UPDATE, DELETE, DROP, ALTER,
   CREATE, or other data-changing statements.
10. Return only SQL without Markdown formatting or explanations.

DATABASE-SPECIFIC INFORMATION:
- Table: registry.registrations
- Nassau County value: NASSAU
- Vehicle record_type: VEH

DATABASE SCHEMA:
{schema}

VEHICLE COLOR BUSINESS GLOSSARY:
{color_reference}

"""
        },
        {
            "role": "user",
            "content": question
        }
    ],
    "think": False,
    "stream": False,
    "options": {
        "num_predict": 256
    }
}

# --------------------------------------------------
# Send question to Qwen
# --------------------------------------------------

response = requests.post(
    url,
    json=payload,
    timeout=(10, 300)
)

response.raise_for_status()

result = response.json()
sql = result["message"]["content"].strip()

# --------------------------------------------------
# Display generated SQL
# --------------------------------------------------

try:
    validate_sql(sql)
    print("\nSQL validation: PASSED")
except Exception as e:
    print(f"\nSQL validation: REJECTED — {e}")
    raise SystemExit(1)

# Enrich SQL with limit of returned rows
sql = enforce_row_limit(sql)

print("\nGenerated SQL:")
print("-" * 50)
print(sql)
print("-" * 50)

print("\nExecuting validated SQL...")

# #### now talk to PostgreSQL
try:
    with psycopg.connect(
        host="localhost",
        port=5432,
        dbname="vehicle_registry",
        user="vehicle_reader",
        options="-c default_transaction_read_only=on"
    ) as conn:

        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout = '30s'")
            cur.execute(sql)

            # rows = cur.fetchall() # disallow expensive operation
            rows = cur.fetchmany(500)

            print("\nQuery Results:")
            print("-" * 50)

            for row in rows:
                print(row)

            print("-" * 50)

except Exception as e:
    print(f"\nDatabase execution failed: {e}")