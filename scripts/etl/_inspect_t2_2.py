import sqlite3

conn = sqlite3.connect('tendertrace_staging.db')
cur = conn.cursor()

cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
print("Staging tables:")
for r in cur.fetchall():
    print(f"  {r[0]}")

for table in ['award_winners', 'org_canonical', 'org_mapping']:
    cur.execute(f"PRAGMA table_info([{table}])")
    cols = cur.fetchall()
    print(f"\n=== {table} ===")
    for c in cols:
        print(f"  {c[1]:25s} {c[2]:15s}")
    cur.execute(f"SELECT COUNT(*) FROM [{table}]")
    print(f"  rows: {cur.fetchone()[0]:,}")

# Sample award_winners
cur.execute("SELECT * FROM award_winners LIMIT 5")
print("\n=== Sample award_winners ===")
cols = [c[1] for c in cur.description]
print(f"  cols: {cols}")
for r in cur.fetchall():
    print(f"  {r}")

# Count distinct winner names
cur.execute("SELECT COUNT(DISTINCT winner_name) FROM award_winners")
print(f"\n  Distinct winner names: {cur.fetchone()[0]:,}")

conn.close()