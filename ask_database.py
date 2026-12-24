import csv
import psycopg
import re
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

# TODO, REMOVE
#color_reference = (config_dir / "color_codes.txt").read_text(
#    encoding="utf-8"
#)

# TODO, may remove due to oversize system prompt
manufacturer_makes = (config_dir / "vehicle_make_lookup.txt").read_text(
    encoding="utf-8"
)

make_lookup_path = config_dir / "vehicle_make_lookup.csv"
with make_lookup_path.open(
    newline="",
    encoding="utf-8"
) as file:
    manufacturer_lookup = list(csv.DictReader(file))


def find_manufacturer_matches(question, lookup):
    question_lower = question.lower()
    matches = []
    for entry in lookup:
        manufacturer = entry["manufacturer"].lower()
        if manufacturer in question_lower:
            matches.append(entry)
    return matches

# handle light/dark color variants
def find_color_matches(question):
    color_variants = {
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
    question_lower = question.lower()
    matches = {}
    for color, codes in color_variants.items():
        if re.search(rf"\b{re.escape(color)}\b", question_lower):
            matches[color] = codes
    return matches

# --------------------------------------------------
# Get question from user
# --------------------------------------------------
question = input("\nWhat would you like to know? ")

# --------------------------------------------------
# Structural retriveval ... 
# --------------------------------------------------

# check if question pertains manufacturer make...
manufacturer_matches = find_manufacturer_matches(
    question,
    manufacturer_lookup
)

if manufacturer_matches:
    manufacturer_reference = "\n".join(
        f"{entry['raw_make']} | {entry['manufacturer']} | "
        f"{entry['confidence']} | {entry['status']}"
        for entry in manufacturer_matches
    )
else:
    manufacturer_reference = "No matching manufacturer entries found."

# check if question pertains color...
color_matches = find_color_matches(question)
if color_matches:
    color_reference = "\n".join(
        f"{color}: {', '.join(codes)}"
        for color, codes in color_matches.items()
    )
else:
    color_reference = "No matching color entries found."

print("\nRetrieved color context:")
print(color_reference)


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
11. When a manufacturer lookup entry is marked PROPOSED,
    do not treat it as a confirmed manufacturer mapping.
    Only use PROPOSED mappings when the user explicitly requests
    exploratory results, and disclose that the mapping is provisional.

DATABASE-SPECIFIC INFORMATION:
- Table: registry.registrations
- Nassau County value: NASSAU
- Vehicle record_type: VEH

DATABASE SCHEMA:
{schema}

VEHICLE COLOR REFERENCE:
{color_reference}

COLOR RULES:
1. registrations.color contains raw DMV color codes.
2. Use only the codes supplied in the color reference.
3. When a standard color is requested, include its light and dark variants when supplied.
4. Do not automatically include two-color combinations.
5. Do not invent color codes.
6. When a color reference is supplied, use ONLY the listed color codes
   in the color filter.
7. Do not use LIKE, ILIKE, wildcards, or guessed color names
   for color matching.
8. Do not add OR conditions that introduce color values
   not supplied in the reference.

VEHICLE MAKE / MANUFACTURER REFERENCE:
{manufacturer_reference}

MANUFACTURER RULES:
1. registrations.make contains raw source values.
2. Only use the raw_make values supplied in the reference.
3. All mappings currently have PROPOSED status.
4. Do not present proposed mappings as verified.
5. Do not infer additional aliases.
6. Never use source_count as a database result.
7. If no matching manufacturer entry is supplied,
   do not guess its raw database value.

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

# TODO: Remove...
print("\nRetrieved manufacturer context:")
print(manufacturer_reference)

# --------------------------------------------------
# Send question to Qwen
# --------------------------------------------------

response = requests.post(
    url,
    json=payload,
    timeout=(10, 300)
)

if not response.ok:
    print(f"\nOllama error: HTTP {response.status_code}")
    print(response.text)
    raise SystemExit(1)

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

            # collects only the columns returned by LLM generated SQL
            columns = [description.name for description in cur.description]

            result_data = [
                dict(zip(columns, row))
                for row in rows
            ]

            print("\nQuery Results:")
            print("-" * 50)

            for row in rows:
                print(dict(zip(columns, row)))

            print("-" * 50)

except Exception as e:
    print(f"\nDatabase execution failed: {e}")
    raise SystemExit(1)


#########################################
# Explain the SQL execution results
# --------------------------------------------------
# Ask Qwen to explain the database results
# --------------------------------------------------

explanation_payload = {
    "model": "qwen3.5:4b",
    "messages": [
        {
            "role": "system",
            "content": """
You are a database results assistant.

Explain database query results in clear, natural English.

RULES:
1. Answer the user's original question using only the supplied results.
2. Never invent, estimate, or change numbers.
3. Do not claim information that the results do not establish.
4. If the results are empty, say no matching records were found.
5. Keep the answer concise and easy to understand.
6. Do not generate SQL.
"""
        },
        {
            "role": "user",
            "content": f"""
Original question:
{question}

Executed SQL:
{sql}

Database results:
{result_data}

Explain these results.
"""
        }
    ],
    "think": False,
    "stream": False,
    "options": {
        "num_predict": 256
    }
}

try:
    explanation_response = requests.post(
        url,
        json=explanation_payload,
        timeout=(10, 300)
    )

    explanation_response.raise_for_status()

    explanation = explanation_response.json()["message"]["content"].strip()

    print("\nNatural Language Answer:")
    print("-" * 50)
    print(explanation)
    print("-" * 50)

except Exception as e:
    print(f"\nCould not generate explanation: {e}")
