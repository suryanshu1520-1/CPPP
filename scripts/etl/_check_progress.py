import sqlite3
conn = sqlite3.connect('tendertrace_staging.db', timeout=10)
cur = conn.cursor()
cur.execute("SELECT field, parsed, quarantined, missing, total FROM parse_stats WHERE task='T1.1' ORDER BY field")
rows = cur.fetchall()
if rows:
    for f, p, q, m, t in rows:
        print(f"{f}: {p:,} parsed, {q:,} quarantined, {m:,} missing, {t:,} total")
else:
    print("No stats yet")
cur.execute("SELECT COUNT(*) FROM quarantine")
print(f"Quarantine rows: {cur.fetchone()[0]:,}")
conn.close()