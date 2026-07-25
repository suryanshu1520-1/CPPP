import sqlite3

def inspect(db_path, tables):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    for table in tables:
        print(f"=== {db_path}:{table} ===")
        cur.execute(f"PRAGMA table_info([{table}])")
        for r in cur.fetchall():
            print(f"  {r[1]:30s} {r[2]:20s}")
        cur.execute(f"SELECT COUNT(*) FROM [{table}]")
        print(f"  -- rows: {cur.fetchone()[0]:,}")
    conn.close()

inspect("aoc_tenders.db", ["aoc_tenders", "aoc_details"])
inspect("tenders_vps.db", ["tenders", "tender_details"])