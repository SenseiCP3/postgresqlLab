"""Check the connection to the local lab database and print version info.

Connects through the local Unix socket as the current Linux user, so no
password is needed.
"""

import getpass

import psycopg


def main() -> None:
    user = getpass.getuser()
    with psycopg.connect(
        dbname="lab",
        user=user,
        host="/var/run/postgresql",
    ) as conn:
        with conn.cursor() as cur:
            cur.execute("SHOW server_version;")
            print("PostgreSQL:", cur.fetchone()[0])

            cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'timescaledb';")
            row = cur.fetchone()
            if row:
                print("TimescaleDB:", row[0])
            else:
                print("TimescaleDB: not enabled in database 'lab' (see README step 4)")


if __name__ == "__main__":
    main()
