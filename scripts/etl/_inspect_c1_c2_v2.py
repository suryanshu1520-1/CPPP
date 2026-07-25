import sqlite3
conn = sqlite3.connect('tendertrace_staging.db')
cur = conn.cursor()

# C1: Residual zz — count rows in VPS tenders that are 'zz' and NOT in org_mapping
cur2 = sqlite3.connect('tenders_vps.db').cursor()
cur2.execute("SELECT COUNT(*) FROM tenders WHERE organisation_name='zz'")
total_zz = cur2.fetchone()[0]

cur.execute("SELECT COUNT(DISTINCT raw_org) FROM org_mapping WHERE raw_org LIKE 'zz||%'")
recovered_unique = cur.fetchone()[0]
cur.execute("SELECT COUNT(*) FROM org_mapping WHERE raw_org LIKE 'zz||%'")
recovered_total = cur.fetchone()[0]
print(f"VPS zz rows: {total_zz:,}")
print(f"Recovered unique JSON orgs: {recovered_unique:,}")
print(f"Recovered total mappings: {recovered_total:,}")
print(f"Residual (unrecovered): {total_zz - recovered_total:,}")

# C2: Cross-source duplicates only (AOC vs VPS same name)
cur.execute("""
    SELECT o1.name, o1.org_id, o1.source, o2.org_id, o2.source
    FROM org_canonical o1
    JOIN org_canonical o2 ON o1.name = o2.name AND o1.org_id < o2.org_id
    WHERE o1.source != o2.source
    ORDER BY o1.name
""")
cross = cur.fetchall()
print(f"\nCross-source name duplicates (AOC vs VPS): {len(cross)}")
# Sample
seen = set()
for r in cross:
    if r[0] not in seen and len(seen) < 30:
        seen.add(r[0])
        print(f"  {r[0][:45]:45s} {r[1]} ({r[2]})  <->  {r[3]} ({r[4]})")

# Check for geographic-only names + TEST
geo = [r for r in cross if r[0].lower() in ('goa','kerala','punjab','assam','odisha','sikkim','manipur','nagaland','tripura','mizoram','meghalaya','haryana','himachal pradesh','uttarakhand','jharkhand','chhattisgarh','telangana','andhra pradesh','madhya pradesh','uttar pradesh','bihar','west bengal','tamil nadu','karnataka','maharashtra','rajasthan','arunachal pradesh','delhi','chandigarh','puducherry','ladakh','jammu and kashmir','andaman and nicobar','lakshadweep','daman and diu','dadra and nagar haveli','goa','nic','test')]
print(f"\nGeographic-only + TEST tokens in cross-source dups: {len(geo)}")
for r in geo:
    print(f"  {r[0][:45]:45s} {r[1]} ({r[2]})  <->  {r[3]} ({r[4]})")

conn.close()