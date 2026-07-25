import sqlite3

# AOC orgs
conn = sqlite3.connect('aoc_tenders.db')
cur = conn.cursor()
cur.execute("SELECT org_name, COUNT(*) as cnt FROM aoc_tenders GROUP BY org_name ORDER BY cnt DESC LIMIT 20")
print("=== AOC top 20 orgs ===")
for r in cur.fetchall():
    print(f"  {r[0]:50s} {r[1]:>8,}")
cur.execute("SELECT COUNT(DISTINCT org_name) FROM aoc_tenders")
print(f"Distinct AOC orgs: {cur.fetchone()[0]:,}")
cur.execute("SELECT COUNT(*) FROM aoc_tenders WHERE org_name='zz'")
print(f"zz rows: {cur.fetchone()[0]:,}")
conn.close()

# VPS orgs
conn = sqlite3.connect('tenders_vps.db')
cur = conn.cursor()
cur.execute("SELECT organisation_name, COUNT(*) as cnt FROM tenders GROUP BY organisation_name ORDER BY cnt DESC LIMIT 20")
print("\n=== VPS top 20 orgs ===")
for r in cur.fetchall():
    print(f"  {r[0]:50s} {r[1]:>8,}")
cur.execute("SELECT COUNT(DISTINCT organisation_name) FROM tenders")
print(f"Distinct VPS orgs: {cur.fetchone()[0]:,}")
conn.close()