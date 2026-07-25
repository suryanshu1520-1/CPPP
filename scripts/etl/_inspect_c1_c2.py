import sqlite3
conn = sqlite3.connect('tendertrace_staging.db')
cur = conn.cursor()

# C1: Residual zz not quarantined
cur.execute("SELECT COUNT(*) FROM quarantine WHERE reason_code='ORG_PLACEHOLDER'")
print("ORG_PLACEHOLDER rows:", cur.fetchone()[0])

cur.execute("SELECT reason_code, COUNT(*) FROM quarantine GROUP BY reason_code ORDER BY COUNT(*) DESC")
print("\nQuarantine by reason:")
for r in cur.fetchall(): print(f"  {r[0]}: {r[1]:,}")

# C2: Cross-source name duplicates
cur.execute("""
    SELECT o1.name, o1.org_id as id1, o1.source as s1, o2.org_id as id2, o2.source as s2
    FROM org_canonical o1
    JOIN org_canonical o2 ON o1.name = o2.name AND o1.org_id < o2.org_id
    ORDER BY o1.name
""")
dups = cur.fetchall()
print(f"\nCross-source name duplicates: {len(dups)}")
for r in dups[:30]:
    print(f"  {r[0][:40]:40s} {r[1]} ({r[2]})  <->  {r[3]} ({r[4]})")
if len(dups) > 30: print(f"  ... and {len(dups)-30} more")

# Check zz residual
cur2 = sqlite3.connect('tenders_vps.db').cursor()
cur2.execute("SELECT COUNT(*) FROM tenders WHERE organisation_name='zz'")
total_zz = cur2.fetchone()[0]
conn2 = sqlite3.connect('tendertrace_staging.db')
cur_stg = conn2.cursor()
cur_stg.execute("SELECT COUNT(*) FROM org_mapping WHERE raw_org LIKE 'zz||%'")
recovered = cur_stg.fetchone()[0]
print(f"\nVPS zz rows: {total_zz:,}")
print(f"Recovered via org_mapping: {recovered:,}")
print(f"Residual (neither recovered nor quarantined): {total_zz - recovered:,}")

conn.close()