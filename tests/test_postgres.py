
import psycopg

# Connect using the read-only database account
conn = psycopg.connect(
    host="localhost",
    port=5432,
    dbname="vehicle_registry",
    user="vehicle_reader"
)

try:
    with conn.cursor() as cur:

        # Verify the database connection
        cur.execute("""
            SELECT current_database(), current_user;
        """)

        database, username = cur.fetchone()

        print(f"Connected to database: {database}")
        print(f"Connected as user: {username}")

        # Test reading actual registration records
        cur.execute("""
            SELECT registration_id, make, model_year
            FROM registry.registrations
            LIMIT 5;
        """)

        print("\nSample registration records:")

        for row in cur.fetchall():
            print(row)

finally:
    conn.close()
    print("\nDatabase connection closed.")
