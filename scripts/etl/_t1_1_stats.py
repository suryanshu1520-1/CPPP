#!/usr/bin/env python3
"""Quick stats check for T1.1 progress."""
import sqlite3, sys
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

conn = sqlite3.connect("tendertrace_staging.db")
cur = conn.cursor()

print("=== T1.1 DATE NORMALIZER — LIVE STATS ===\n")

# Overall
cur.execute("SELECT status, COUNT(*) FROM staging_dates GROUP BY status ORDER BY COUNT(*) DESC")
print("Date field status:")
total = 0
for s, c in cur.fetchall():
    print(f"  {s:15s}: {c:>12,}")
    total += c
print(f"  {'TOTAL':15s}: {total:>12,}")

# Per DB
for db in ["aoc_tenders.db", "tenders_vps.db"]:
    cur.execute("SELECT status, COUNT(*) FROM staging_dates WHERE source_db=? GROUP BY status", (db,))
    print(f"\n{db}:")
    for s, c in cur.fetchall():
        print(f"  {s:15s}: {c:>12,}")

# Quarantine
cur.execute("SELECT COUNT(*) FROM quarantine")
q = cur.fetchone()[0]
print(f"\nQuarantine rows: {q:,}")

cur.execute("SELECT reason_code, COUNT(*) FROM quarantine GROUP BY reason_code ORDER BY COUNT(*) DESC")
print("Quarantine by reason:")
for r, c in cur.fetchall():
    print(f"  {r:25s}: {c:>8,}")

# Per field
cur.execute("SELECT field, COUNT(*) FROM staging_dates GROUP BY field ORDER BY field")
print("\nFields processed:")
for f, c in cur.fetchall():
    print(f"  {f:40s}: {c:>10,}")

conn.close()