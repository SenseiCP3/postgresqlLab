# PostgreSQL Lab

A simple checklist for setting up a PostgreSQL 18 + TimescaleDB + Python playground.

Work through the steps in order. Tick each box as you go.

No passwords are used. The lab is local only: you connect through the Unix socket as your own Linux user.

## 1. System packages (apt)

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

## 2. Create your database role and database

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

## 3. Python virtual environment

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

## 4. TimescaleDB extension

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

## 5. Check the Python connection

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

- `psql -d lab -c '\dt'` or  
- Run in prompt `psql -d lab` :  
  `\dt` List tables in current schema  
  `\dt *.*`	List tables across all schemas  
  `\dx` show extensions  
  `\d table_name`	Show table structure  
  `\dt+`	List tables with additional details  
  `\dn` 	List schemas  
  `\l`  	List databases  
  `\c database_name` 	Connect to a database  
