#!/usr/bin/env python3
"""
T0.3 — Provenance Baseline
SHA-256 hash both raw DBs, record scrape windows, publish audit baseline.
First link of the provenance chain the blueprint promises.
Raw DBs stay immutable archives forever.
"""
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone

if hasattr(__import__('sys').stdout, 'reconfigure'):
    __import__('sys').stdout.reconfigure(encoding='utf-8')

# Raw DBs — immutable archives
RAW_DBS = [
    {
        "name": "aoc_tenders.db",
        "role": "award_of_contract",
        "scrape_window": "2026-06-18 to 2026-06-24",
        "scraper_timezone": "CET/CEST (+02:00)",
        "tables": ["aoc_list_queue", "aoc_tenders", "aoc_details"]
    },
    {
        "name": "tenders_vps.db",
        "role": "tender_notices",
        "scrape_window": "2026-06-16 to 2026-06-17",
        "scraper_timezone": "CET/CEST (+02:00)",
        "tables": ["tenders", "tender_details"]
    }
]

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "..", "scratch")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "provenance_baseline.json")


def sha256_file(filepath):
    """Compute SHA-256 hash of a file using 64KB chunks."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def get_db_metadata(db_path):
    """Extract row counts and page counts from SQLite DB."""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    # Page size and count
    cur.execute("PRAGMA page_size")
    page_size = cur.fetchone()[0]
    cur.execute("PRAGMA page_count")
    page_count = cur.fetchone()[0]

    # Journal mode
    cur.execute("PRAGMA journal_mode")
    journal_mode = cur.fetchone()[0]

    # Table row counts
    tables = {}
    cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    for (tbl_name,) in cur.fetchall():
        cur.execute(f"SELECT COUNT(*) FROM [{tbl_name}]")
        tables[tbl_name] = cur.fetchone()[0]

    conn.close()
    return {
        "page_size_bytes": page_size,
        "page_count": page_count,
        "journal_mode": journal_mode,
        "tables": tables
    }


def main():
    print("=" * 70)
    print("  T0.3 — PROVENANCE BASELINE")
    print(f"  Started: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 70)

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    baseline = {
        "charter_task": "T0.3",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "audit_basis": "DATABASE_AUDIT.md (2026-07-16)",
        "raw_dbs": []
    }

    for db_info in RAW_DBS:
        db_path = os.path.join(os.path.dirname(__file__), "..", db_info["name"])
        db_path = os.path.normpath(db_path)

        if not os.path.exists(db_path):
            print(f"  [FATAL] {db_info['name']} not found at {db_path}")
            continue

        file_size = os.path.getsize(db_path)
        file_mtime = datetime.fromtimestamp(
            os.path.getmtime(db_path), tz=timezone.utc
        ).isoformat()

        print(f"\n  Hashing {db_info['name']} ({file_size / (1024**3):.2f} GB)...")
        sha256 = sha256_file(db_path)
        print(f"    SHA-256: {sha256}")

        print(f"  Extracting metadata from {db_info['name']}...")
        metadata = get_db_metadata(db_path)

        # Check for WAL sidecars
        wal_path = db_path + "-wal"
        shm_path = db_path + "-shm"
        wal_exists = os.path.exists(wal_path)
        shm_exists = os.path.exists(shm_path)
        wal_size = os.path.getsize(wal_path) if wal_exists else 0

        db_record = {
            "filename": db_info["name"],
            "role": db_info["role"],
            "sha256": sha256,
            "file_size_bytes": file_size,
            "file_modified_at": file_mtime,
            "scrape_window": db_info["scrape_window"],
            "scraper_timezone": db_info["scraper_timezone"],
            "wal_sidecar_present": wal_exists,
            "wal_sidecar_size_bytes": wal_size,
            "shm_sidecar_present": shm_exists,
            "immutable_archive": True,
            **metadata
        }

        baseline["raw_dbs"].append(db_record)

        print(f"    Pages: {metadata['page_count']:,} ({metadata['page_size_bytes']} bytes each)")
        print(f"    Journal: {metadata['journal_mode']}")
        print(f"    WAL sidecar: {'present (' + str(wal_size) + ' B)' if wal_exists else 'absent'}")
        for tbl, count in metadata["tables"].items():
            print(f"    Table {tbl}: {count:,} rows")

    # Write baseline JSON
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(baseline, f, indent=2, ensure_ascii=False)

    print(f"\n  Provenance baseline written to: {OUTPUT_FILE}")
    print(f"  Raw DBs declared immutable archives. Hashes recorded.")
    print(f"  This is the first link of the provenance chain.")
    print("=" * 70)


if __name__ == "__main__":
    main()