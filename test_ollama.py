
import psycopg
import requests
from pathlib import Path

# Connect using the read-only database account
conn = psycopg.connect(
    host="localhost",
    port=5432,
    dbname="vehicle_registry",
    user="vehicle_reader"
)


url = "http://localhost:11434/api/chat"

# Load database schema from the configuration file
schema = Path("config/vehicle_schema.txt").read_text(encoding="utf-8")

payload = {
    "model": "qwen3.5:4b",
    "messages": [
        {
            "role": "system",
            "content": f"""
You are an expert PostgreSQL SQL assistant.

Translate natural-language questions into valid PostgreSQL SQL.

Rules:
1. Use ONLY tables and columns in the supplied schema.
2. Never invent column names or table names.
3. Always use fully qualified table names, including the schema.
4. Do not invent or expand filter values.
5. Use exact database values supplied in the instructions.
6. Return only SQL. Do not explain the query.

Database-specific information:
- The table is registry.registrations.
- The county value for Nassau County is 'NASSAU'.
- Vehicle records have record_type = 'VEH'.

DATABASE SCHEMA:
{schema}
"""
        },
        {
            "role": "user",
            "content": """
Find the top 10 vehicle makes by registration count
in Nassau County.

Requirements:
- Only include record_type = 'VEH'
- Group results by make
- Sort by registration count, highest first
- Return only the top 10
"""
        }
    ],
    "think": False,
    "stream": False,
    "options": {
        "num_predict": 256
    }
}

response = requests.post(
    url,
    json=payload,
    timeout=(10, 300)
)

response.raise_for_status()

result = response.json()

print("Generated SQL:")
print(result["message"]["content"])
