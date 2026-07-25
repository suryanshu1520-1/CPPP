#!/usr/bin/env python3
"""Inspect raw DB schemas to inform ETL script design."""
import sqlite3
import json
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

def inspect_db(db_path, label):
    print(f"\n{'='*70}")
    print(f"  {label}: {db_path}")
    print(f"{'='*70}")
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    tables = [r[0] for r in cur.fetchall()]
    
    for tbl in tables:
        cur.execute(f"SELECT COUNT(*) FROM [{tbl}]")
        count = cur.fetchone()[0]
        cols = cur.execute(f"PRAGMA table_info([{tbl}])").fetchall()
        print(f"\n  Table: {tbl} ({count:,} rows)")
        for c in cols:
            print(f"    {c[1]:35s} {c[2] or '':15s} {'NOT NULL' if c[3] else '':10s} {'PK' if c[5] else ''}")
    
    conn.close()

# Inspect AOC
inspect_db("aoc_tenders.db", "AOC (Award of Contract)")

# Inspect VPS
inspect_db("tenders_vps.db", "VPS (Tender Notices)")

# Sample one JSON from each details table to see keys
print(f"\n{'='*70}")
print("  JSON KEY SAMPLES")
print(f"{'='*70}")

conn = sqlite3.connect("aoc_tenders.db")
cur = conn.cursor()
cur.execute("SELECT details_json FROM aoc_details LIMIT 1")
row = cur.fetchone()
if row:
    j = json.loads(row[0])
    print("\n  aoc_details JSON keys:")
    for k in sorted(j.keys()):
        val = str(j[k])[:80]
        print(f"    {k:40s} = {val}")
conn.close()

conn = sqlite3.connect("tenders_vps.db")
cur = conn.cursor()
cur.execute("SELECT details_json FROM tender_details LIMIT 1")
row = cur.fetchone()
if row:
    j = json.loads(row[0])
    print("\n  tender_details JSON keys:")
    for k in sorted(j.keys()):
        val = str(j[k])[:80]
        print(f"    {k:40s} = {val}")
conn.close()

# Sample some date values to understand format
print(f"\n{'='*70}")
print("  DATE FORMAT SAMPLES")
print(f"{'='*70}")

conn = sqlite3.connect("aoc_tenders.db")
cur = conn.cursor()
print("\n  aoc_tenders date columns (5 samples):")
cur.execute("SELECT aoc_date FROM aoc_tenders WHERE aoc_date IS NOT NULL LIMIT 5")
for r in cur.fetchall():
    print(f"    aoc_date: {r[0]}")
conn.close()

conn = sqlite3.connect("tenders_vps.db")
cur = conn.cursor()
print("\n  tenders date columns (5 samples):")
cur.execute("SELECT e_published_date, closing_date, opening_date FROM tenders LIMIT 5")
for r in cur.fetchall():
    print(f"    e_published: {r[0]}  closing: {r[1]}  opening: {r[2]}")
conn.close()