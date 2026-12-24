# Self-contained local AI + PostgreSQL

There are 2 labs in this repo.

## Lab 1 -- to demonstrate the use of a local AI, backed by the data source from New York DMV vehicle registration information, persisted in PostgreSQL.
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

## Lab 2 -- to demonstrate the use of timescaledb extention of PostgreSQL to manage high frequency, time-series type of data.


### Checklist for setting up a PostgreSQL 18 + TimescaleDB + Python playground.

Work through the steps in order. Tick each box as you go.

No passwords are used. The lab is local only: you connect through the Unix socket as your own Linux user.

#### 1. System packages (apt)

- [ ] Update package lists
  ```bash
  sudo apt update
  ```
- [ ] Install PostgreSQL 18, Python venv support, and pip
  ```bash
  sudo apt install -y postgresql-18 postgresql-contrib python3-venv python3-pip
  ```
- [ ] Start PostgreSQL
  ```bash
  sudo service postgresql start
  ```
  > WSL2 note: if `service` doesn't work, check whether systemd is enabled in `/etc/wsl.conf`. You may need to start it manually each time you open a terminal.

#### 2. Create your database role and database

Create a PostgreSQL role named after your Linux user. It has no password, so it can only be used from this machine by you.

- [ ] Create the role (superuser, because `CREATE EXTENSION timescaledb` needs it)
  ```bash
  sudo -u postgres createuser --superuser $USER
  ```
- [ ] Create the lab database
  ```bash
  createdb lab
  ```
- [ ] Test the login (no password asked)
  ```bash
  psql -d lab -c "SELECT version();"
  ```

#### 3. Python virtual environment

- [ ] Go to the project folder
  ```bash
  cd ~/projects/postgresqlLab
  ```
- [ ] Create the venv
  ```bash
  python3 -m venv .venv
  ```
- [ ] Activate it (do this every time you open a new terminal)
  ```bash
  source .venv/bin/activate
  ```
- [ ] Install Python requirements
  ```bash
  pip install -r requirements.txt
  ```

#### 4. TimescaleDB extension

- [ ] Add the Timescale apt repository and install TimescaleDB for PostgreSQL 18.
  Follow the current steps on the official install page (docs.timescale.com), since the repo commands change over time. The package name is `timescaledb-2-postgresql-18`.
- [ ] Run the tuning helper (it edits `postgresql.conf` for you)
  ```bash
  sudo timescaledb-tune --quiet --yes
  ```
- [ ] Restart PostgreSQL
  ```bash
  sudo service postgresql restart
  ```
- [ ] Enable the extension in your lab database
  ```bash
  psql -d lab -c "CREATE EXTENSION IF NOT EXISTS timescaledb;"
  ```
- [ ] Confirm it's installed
  ```bash
  psql -d lab -c "\dx"
  ```

#### 5. Check the Python connection

- [ ] With the venv active, run:
  ```bash
  python check_connection.py
  ```
  You should see the PostgreSQL version and the TimescaleDB version printed.

---

## Project files

- `requirements.txt`: `psycopg[binary]` (PostgreSQL driver for Python)
- `.venv/`: the virtual environment (ignored by git)
- `check_connection.py`: tests the connection from step 5

## Troubleshooting

- **Connection refused / could not connect to socket:** PostgreSQL isn't running. Run `sudo service postgresql start`.
- **`role "<name>" does not exist`:** the role from step 2 wasn't created. Re-run the `createuser` command.
- **TimescaleDB not listed in `\dx`:** check that `shared_preload_libraries` includes `timescaledb` in `postgresql.conf`, then restart.
- **Only use this setup locally.** The role has no password, so don't expose the PostgreSQL port to a network.

## Quick Commands:
- `sudo service postgresql start`
- `sudo service postgresql stop`
- `sudo service postgresql status`
- `psql -U vehicle_reader -d vehicle_registry -c '\dt'`  for lab 1  
- `psql -d lab -c '\dt'` for lab 2
- Run in postgresql shell:  
  `psql -U vehicle_reader -d vehicle_registry`  for lab 1  
  `psql -d lab`  for lab 2  
  `\dt` List tables in current schema  
  `\dt *.*`	List tables across all schemas  
  `\dx` show extensions  
  `\d table_name`	Show table structure  
  `\dt+`	List tables with additional details  
  `\dn` 	List schemas  
  `\l`  	List databases  
  `\c database_name` 	Connect to a database  

# Lab 1 NY DMV Registration record
## PostGreSQL manual ingestion from .csv file

Run interactive mode:
```
sudo -u postgres psql -d vehicle_registry
```

Create an intermediate "staging" table to sanitize data prior to import...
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


Grant ownership and schema permissions:
```
CREATE ROLE vehicle_admin
WITH LOGIN
PASSWORD 'replace_with_a_strong_password';

ALTER DATABASE vehicle_registry OWNER TO vehicle_admin;
GRANT ALL ON SCHEMA registry TO vehicle_admin;
GRANT ALL ON SCHEMA staging TO vehicle_admin;
```

Access interactive psql via user role: `vehicle_admin` 
```
psql -h localhost -U vehicle_admin -d vehicle_registry
```


Create the actual store "registry" table  to recieve post sanitized data from "staging" table:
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
2. Export the key in your shell. Do not commit it to git:
   ```bash
   export ANTHROPIC_API_KEY=sk-ant-...
   ```
   To make this persistent, add the line to `~/.bashrc`. Alternatively, store it in `.env` (ignored by git) and load it with `set -a; source .env; set +a`.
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
