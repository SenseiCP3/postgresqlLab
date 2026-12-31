# Self-contained local AI + PostgreSQL

A lab that demonstrates a local AI (Qwen running under Ollama) answering natural-language questions about New York DMV vehicle registration data stored in PostgreSQL.

## Lab Overview: Local AI backed by New York DMV vehicle registration data, persisted in PostgreSQL

1. Phase 1 — Infrastructure
   PostgreSQL, Ollama, Qwen and database access.
2. Phase 2 — Basic Text-to-SQL
   Python sends a natural-language question to Qwen. Qwen generates SQL.
3. Phase 3 — SQL validation and execution
   Validate the generated SQL and execute it using vehicle_reader.
4. Phase 4 — Improve accuracy
   Give Qwen schema information, column descriptions and business definitions.
5. Phase 5 — Conversational database agent
   Support follow-up questions and conversational context.
6. Phase 6 — User interface
   Build a simple Streamlit application to display questions, SQL, results and explanations.

![The natural-language workflow build out...](image.png)

### Lesson learned:
1. Invented filters: Qwen would add conditions the user never requested, such as arbitrary expiration-date ranges or registration-validity checks, so we introduced explicit prompt rules to prevent assumptions.
2. Incorrect SQL structure: We encountered malformed or unexpected SQL, including issues with multiple SELECT statements, aliases, and percentage calculations; we strengthened SQL generation rules and validation.
3. SQLGlot validation: We introduced SQLGlot to parse generated SQL and inspect its structure, enforce SELECT-only queries, restrict table access, reject unsafe statements, and apply row limits.
4. Business-rule validation: We added custom checks beyond basic SQL syntax, including date-boundary validation for monthly and yearly percentage calculations, numerator/denominator relationships, and checks involving nested SQL expressions.
5. Incorrect interpretation of business terminology: Qwen confused record categories, registration classes, and physical body types, so we introduced lookup references and explicit classification rules to guide its SQL generation.

The bigger lesson: Qwen can generate syntactically valid SQL that is still logically wrong. We're building multiple guardrails—prompt instructions, structured lookup context, SQLGlot validation, and custom business-rule validation—to catch those mistakes before SQL reaches PostgreSQL.

### Example User Prompts:
- How many vehicle registrations are currently in the database?
- How many vehicle registrations belong to each registration class?
- What are the 10 most common vehicle makes in the database?
- How many vehicle registrations are there for each body type?
- How many vehicle registrations expire in each year?
- How many vehicle registrations expire in each month of 2027?
- What percentage of vehicle registrations expiring in 2027 expire in each month?
- Compare vehicle registrations expiring in each month of 2027 with the same month in 2028. Show the registration count for each year and the percentage change for each month. List all twelve months in chronological order.
- Which 10 counties have the highest number of vehicle registrations?
- How many vehicle registrations are there for each fuel type?

## Prerequisites

- PostgreSQL 18, Python venv support, and pip:
  ```bash
  sudo apt update
  sudo apt install -y postgresql-18 postgresql-contrib python3-venv python3-pip
  sudo service postgresql start
  ```
  > WSL2 note: if `service` doesn't work, check whether systemd is enabled in `/etc/wsl.conf`.
- Python environment, from the project folder:
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  pip install -r requirements.txt
  ```
- Ollama and Qwen (see [Local LLM setup](#local-llm-setup-based-on-laptop-cpugpumem-spec)).

## Project files

- `ask_database.py`: the natural-language question entry point (Text-to-SQL, validation, execution).
- `llm_providers.py`: model backends (Ollama/Qwen by default, optional Anthropic Haiku).
- `sql_validator.py`: SQLGlot-based validation and business-rule checks.
- `inspect_monthly_sql.py`: debugging helper that prints the SQLGlot parse tree for the monthly comparison query.
- `config/`: schema, column descriptions, and lookup references used to guide SQL generation.
- `image.png`: workflow diagram.
- `requirements.txt`: Python dependencies.
- `tests/`: test scripts, see [Running tests](#running-tests).

## Quick Commands

- `sudo service postgresql start`
- `sudo service postgresql stop`
- `sudo service postgresql status`
- `psql -U vehicle_reader -d vehicle_registry -c '\dt'`
- Run in postgresql shell:
  `psql -U vehicle_reader -d vehicle_registry`
  - `\dt` List tables in current schema
  - `\dt *.*` List tables across all schemas
  - `\dx` show extensions
  - `\d table_name` Show table structure
  - `\dt+` List tables with additional details
  - `\dn` List schemas
  - `\l` List databases
  - `\c database_name` Connect to a database

## Running tests

Run these from the project root, with the venv active.

Unit tests (no running services needed):
```bash
python -m unittest tests.test_sql_validation tests.test_validator_rules
```

Manual smoke tests (need PostgreSQL and/or Ollama running):
```bash
python tests/test_postgres.py   # checks the vehicle_reader database login and sample rows
python tests/test_ollama.py     # asks Qwen for SQL through the Ollama API
```

# NY DMV Registration record
## PostgreSQL manual ingestion from .csv file
Download from:
`https://data.ny.gov/Transportation/ALL-CAR-REGISTRATIONS/dafn-fsu9/about_data`

Now put on your DBA hat and setup some tables.  
Assume you already have a postgres db `vehicle_registry` set up, run interactive mode:
```
sudo -u postgres psql -d vehicle_registry
```

Create the owner role for the new DB, still as `postgres`:
```
CREATE ROLE vehicle_admin
WITH LOGIN
PASSWORD 'replace_with_a_strong_password';

ALTER DATABASE vehicle_registry OWNER TO vehicle_admin;
```

Connect as `vehicle_admin`. Every remaining step (staging, registry, insert, verify) runs as this role, so the owner of every object is the same:
```
psql -h localhost -U vehicle_admin -d vehicle_registry
```

We *could* directly dump the raw data in, but we should try to validate and sanitize the data prior.  This part is crucial because we need to do some howework on what we are dealing with (e.g. date format, zipcodes can be prefixed with '0', enumerations of DMV code definitions on body_type/fuel_type/color, or if fields can be nullable, Y/N translates to bool, etc) with data inconsistencies that mess up our import.  Let's take all of them in as TEXT so we can examine.  Create an intermediate "staging" table:
```
CREATE SCHEMA staging;

CREATE TABLE staging.registrations_raw (
    record_type TEXT,
    vin TEXT,
    registration_class TEXT,
    city TEXT,
    state TEXT,
    zip TEXT,
    county TEXT,
    model_year TEXT,
    make TEXT,
    body_type TEXT,
    fuel_type TEXT,
    unladen_weight TEXT,
    maximum_gross_weight TEXT,
    passengers TEXT,
    reg_valid_date TEXT,
    reg_expiration_date TEXT,
    color TEXT,
    scofflaw_indicator TEXT,
    suspension_indicator TEXT,
    revocation_indicator TEXT
);

\copy staging.registrations_raw
FROM '/tmp/vehicle_import/NYSVehicleSnowmobileBoatRegistrations20261222.csv'
WITH (
    FORMAT CSV,
    HEADER TRUE,
    QUOTE '"'
);
```

Create the actual store "registry" table  to recieve post-sanitized data from "staging" table:
```
CREATE SCHEMA IF NOT EXISTS registry;

CREATE TABLE registry.registrations (
    registration_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    record_type TEXT,
    vin TEXT,
    registration_class TEXT,
    city TEXT,
    state TEXT,
    zip TEXT,
    county TEXT,
    model_year INTEGER,
    make TEXT,
    body_type TEXT,
    fuel_type TEXT,
    unladen_weight BIGINT,
    maximum_gross_weight BIGINT,
    passengers INTEGER,
    reg_valid_date DATE,
    reg_expiration_date DATE,
    color TEXT,
    scofflaw_indicator BOOLEAN,
    suspension_indicator BOOLEAN,
    revocation_indicator BOOLEAN,

    imported_at TIMESTAMPTZ DEFAULT NOW()
);
```

Bulk insert the data after verifying the data in staging table fits nicely to registry table:
```
INSERT INTO registry.registrations (
    record_type,
    vin,
    registration_class,
    city,
    state,
    zip,
    county,
    model_year,
    make,
    body_type,
    fuel_type,
    unladen_weight,
    maximum_gross_weight,
    passengers,
    reg_valid_date,
    reg_expiration_date,
    color,
    scofflaw_indicator,
    suspension_indicator,
    revocation_indicator
)
SELECT
    NULLIF(TRIM(record_type), ''),
    NULLIF(TRIM(vin), ''),
    NULLIF(TRIM(registration_class), ''),
    NULLIF(TRIM(city), ''),
    NULLIF(TRIM(state), ''),
    NULLIF(TRIM(zip), ''),
    NULLIF(TRIM(county), ''),
    NULLIF(TRIM(model_year), '')::INTEGER,
    NULLIF(TRIM(make), ''),
    NULLIF(TRIM(body_type), ''),
    NULLIF(TRIM(fuel_type), ''),
    NULLIF(REPLACE(TRIM(unladen_weight), ',', ''), '')::BIGINT,
    NULLIF(REPLACE(TRIM(maximum_gross_weight), ',', ''), '')::BIGINT,
    NULLIF(TRIM(passengers), '')::INTEGER,
    TO_DATE(NULLIF(TRIM(reg_valid_date), ''), 'MM/DD/YYYY'),
    TO_DATE(NULLIF(TRIM(reg_expiration_date), ''), 'MM/DD/YYYY'),
    NULLIF(TRIM(color), ''),
    CASE UPPER(TRIM(scofflaw_indicator))
        WHEN 'Y' THEN TRUE
        WHEN 'N' THEN FALSE
        ELSE NULL
    END,
    CASE UPPER(TRIM(suspension_indicator))
        WHEN 'Y' THEN TRUE
        WHEN 'N' THEN FALSE
        ELSE NULL
    END,
    CASE UPPER(TRIM(revocation_indicator))
        WHEN 'Y' THEN TRUE
        WHEN 'N' THEN FALSE
        ELSE NULL
    END
FROM staging.registrations_raw;
```

Verify:
```
vehicle_registry=> SELECT COUNT(*) FROM registry.registrations;
  count   
----------
 12543659
(1 row)
```

## Read-only role for the app: vehicle_reader

The app, `tests/test_postgres.py`, and `tests/test_ollama.py` connect as `vehicle_reader`. This role can read the registry data but cannot change it. It is the last line of defense: if Qwen or Haiku generates SQL that would update or delete records, SQLGlot validation should reject it first, and PostgreSQL then refuses the write because this role has no INSERT, UPDATE, DELETE, or DDL privileges. Create it after `registry.registrations` exists, running as `vehicle_admin`:
```
CREATE ROLE vehicle_reader
WITH LOGIN
PASSWORD 'replace_with_a_strong_password';

GRANT CONNECT ON DATABASE vehicle_registry TO vehicle_reader;
GRANT USAGE ON SCHEMA registry TO vehicle_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA registry TO vehicle_reader;
```

The app connects without a password, so give libpq the password through `PGPASSWORD` or `~/.pgpass` (format `localhost:5432:vehicle_registry:vehicle_reader:<password>`).

Verify that reads work and writes are refused:
```
psql -h localhost -U vehicle_reader -d vehicle_registry -c 'SELECT COUNT(*) FROM registry.registrations;'
psql -h localhost -U vehicle_reader -d vehicle_registry -c 'DELETE FROM registry.registrations;'
# expected: ERROR:  permission denied for table registrations
```

## Local LLM setup based on laptop CPU/GPU/MEM spec:
Candidates:  
Qwen3.5 4B	Primary candidate  
Qwen3 4B	Comparison / baseline  
Qwen3.5 9B	Future experiment, likely too large for comfortable GPU-only use  

Install Ollama engine to run the model:  
`curl -fsSL https://ollama.com/install.sh | sh`  
To install:  
`ollama pull qwen3.5:4b`  
To run:  
`ollama run qwen3.5:4b`  
To confirm that it's using your GPU and not CPU:  
```
ollama ps

NAME          ID              SIZE      PROCESSOR    CONTEXT    RUNNER      UNTIL    
qwen3.5:4b    d8b0f5e9760c    3.1 GB    100% GPU     4096       llamacpp    4 minutes fromnow    
```
To stop:  
`ollama stop qwen3.5:4b`

## Optional: use Anthropic Haiku instead of Qwen

`ask_database.py` chooses its model backend with the `LLM_PROVIDER` environment variable:

| `LLM_PROVIDER` | Backend | Needs |
|---|---|---|
| `ollama` (default) | Local Qwen via Ollama | Ollama running with `qwen3.5:4b` |
| `anthropic` | Anthropic API, `claude-haiku-5-5` | `ANTHROPIC_API_KEY` set |

The Qwen setup above is unchanged, and it stays the default when `LLM_PROVIDER` is not set.

1. Create an API key in the Anthropic Console (https://console.anthropic.com).
2. Make the key available to the script as the `ANTHROPIC_API_KEY` environment variable. Do not commit it to git.
3. Run with Haiku:
   ```bash
   LLM_PROVIDER=anthropic .venv/bin/python ask_database.py
   ```
4. Run with Qwen, as before:
   ```bash
   .venv/bin/python ask_database.py
   ```

Optional environment variables:
- `ANTHROPIC_MODEL`: override the Claude model ID (default `claude-haiku-5-5`).
- `OLLAMA_MODEL`: override the Ollama model tag (default `qwen3.5:4b`).

Each question sent to Haiku makes two API calls, one to generate the SQL and one to explain the results, so it uses tokens.

## Troubleshooting

- **Connection refused / could not connect to socket:** PostgreSQL isn't running. Run `sudo service postgresql start`.
- **Only use this setup locally.** Keep the PostgreSQL port and Ollama off any network you don't control.
