# Cline Task Inbox: Heavy Lifting Tasks

Please take over the following heavy-lifting verification and data uploading tasks:

---

## Task 1: CPPP Database Integrity Verification
Verify the integrity, record count, and schema consistency of the newly translated SQLite databases.

### Action Items:
1. Run the integrity script:
   ```bash
   python scratch/verify_integrity.py
   ```
2. Inspect the output to verify row counts, column counts, and database schemas.
3. Validate that there are no empty fields, null values, or anomalous zero-value contracts in the `aoc_clean` table.
4. Report any validation failures or schema discrepancies.

---

## Task 2: Cloudflare R2 Precomputation & Upload
Recompile the global dashboard statistics and organization scorecards, and upload all files (including the 1.89 GB `dashboard_lite.db` database) to Cloudflare R2 storage.

### R2 Credentials:
- **REDACTED 2026-07-17** — plaintext access key + secret were committed here (decd6c9, pushed to public GitHub 2026-07-13). Treat as compromised; rotate in Cloudflare dashboard. Scripts read `R2_ACCESS`/`R2_SECRET` from env — never put credentials in repo files.
- **Bucket Name**: `tendertrace`

### Action Items:
1. Run the single-pass precomputation and upload script:
   ```bash
   python scripts/precompute_to_r2.py
   ```
   *This compiles and uploads global stats, spending trends, leaderboards, provenance data, red flags, and all 1,791 organization scorecards.*
2. Upload the SQLite database for full-text search:
   ```bash
   python scripts/upload_db_to_r2.py
   ```
   *This uploads the 1.89 GB `dashboard_lite.db` database file.*
