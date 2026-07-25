import sqlite3
conn = sqlite3.connect('tendertrace_staging.db')
cur = conn.cursor()

# Check LARSEN variants
cur.execute("SELECT vendor_raw, COUNT(*) FROM award_winners WHERE vendor_raw LIKE '%LARSEN%' GROUP BY vendor_raw ORDER BY COUNT(*) DESC")
print("LARSEN variants:")
for r in cur.fetchall():
    print(f"  {r[0][:60]:60s} {r[1]:>8,}")

# Check current vendor_canonical schema
cur.execute("PRAGMA table_info([vendor_canonical])")
print("\nvendor_canonical cols:", [(r[1], r[2]) for r in cur.fetchall()])
cur.execute("PRAGMA table_info([vendor_mapping])")
print("vendor_mapping cols:", [(r[1], r[2]) for r in cur.fetchall()])

# Check for fused M/S names
cur.execute("SELECT vendor_raw, COUNT(*) FROM award_winners WHERE vendor_raw LIKE '%M/S%M/S%' GROUP BY vendor_raw ORDER BY COUNT(*) DESC LIMIT 20")
print("\nFused M/S names (top 20):")
for r in cur.fetchall():
    print(f"  {r[0][:70]:70s} {r[1]:>8,}")

# Truncation check: max length distribution
cur.execute("SELECT LENGTH(vendor_raw), COUNT(*) FROM award_winners GROUP BY LENGTH(vendor_raw) ORDER BY LENGTH(vendor_raw) DESC LIMIT 20")
print("\nMax vendor_raw lengths:")
for r in cur.fetchall():
    print(f"  {r[0]:>3} chars: {r[1]:>8,}")

conn.close()