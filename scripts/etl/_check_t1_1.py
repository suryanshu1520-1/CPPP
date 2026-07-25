import sqlite3
conn = sqlite3.connect('tendertrace_staging.db', timeout=60)
cur = conn.cursor()
cur.execute("SELECT COUNT(*) FROM staging_dates WHERE field='scraped_at'")
print(f"scraped_at rows: {cur.fetchone()[0]:,}")
cur.execute("SELECT COUNT(*) FROM staging_dates")
print(f"Total rows: {cur.fetchone()[0]:,}")
conn.close()