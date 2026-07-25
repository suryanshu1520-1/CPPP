import sqlite3

conn = sqlite3.connect('tendertrace_staging.db')
cur = conn.cursor()

# Check all tables for value/price columns
cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
tables = [r[0] for r in cur.fetchall()]
print("Tables:", tables)

# Check if award_winners has internal_id to link back
cur.execute("PRAGMA table_info([award_winners])")
print("\naward_winners cols:", [(r[1], r[2]) for r in cur.fetchall()])

# Check value_review
cur.execute("PRAGMA table_info([value_review])")
print("\nvalue_review cols:", [(r[1], r[2]) for r in cur.fetchall()])

# Check parse_stats
cur.execute("SELECT * FROM parse_stats WHERE task='T1.1' OR task='T1.2' LIMIT 10")
print("\nparse_stats sample:")
for r in cur.fetchall():
    print(f"  {r}")

conn.close()