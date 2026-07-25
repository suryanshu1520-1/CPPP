import sqlite3, json

def check_json_orgs():
    # AOC: check state rows' JSON org
    conn = sqlite3.connect('aoc_tenders.db')
    cur = conn.cursor()
    cur.execute("""
        SELECT t.org_name, j.details_json 
        FROM aoc_tenders t 
        JOIN aoc_details j ON t.internal_id = j.internal_id 
        WHERE t.org_name IN ('West Bengal','Maharashtra','Kerala','zz')
        LIMIT 5
    """)
    print("=== AOC state rows JSON org ===")
    for r in cur.fetchall():
        org = r[0]
        try:
            j = json.loads(r[1])
            json_org = j.get('Organisation Name','')
            print(f"  org_name='{org}' -> JSON Org='{json_org[:80]}'")
        except:
            print(f"  org_name='{org}' -> JSON_PARSE_FAIL")
    conn.close()

    # VPS JSON keys + org sample
    conn = sqlite3.connect('tenders_vps.db')
    cur = conn.cursor()
    cur.execute("SELECT details_json FROM tender_details LIMIT 3")
    print("\n=== VPS JSON keys ===")
    for r in cur.fetchall():
        try:
            j = json.loads(r[0])
            keys = list(j.keys())
            org_keys = [k for k in keys if any(w in k.lower() for w in ['org','department','buyer','organisation','authority','procuring','ministry'])]
            print(f"  keys: {keys[:15]}...")
            if org_keys:
                print(f"  org-related: {org_keys}")
        except:
            print("  JSON_PARSE_FAIL")
        break

    # VPS zz rows JSON org
    cur.execute("""
        SELECT t.organisation_name, j.details_json 
        FROM tenders t 
        JOIN tender_details j ON t.internal_id = j.internal_id 
        WHERE t.organisation_name='zz'
        LIMIT 3
    """)
    print("\n=== VPS 'zz' rows JSON org ===")
    for r in cur.fetchall():
        try:
            j = json.loads(r[1])
            json_org_keys = [k for k in j.keys() if any(w in k.lower() for w in ['org','department','buyer','organisation','authority','procuring','ministry'])]
            print(f"  org_name='zz'")
            print(f"  JSON keys: {list(j.keys())[:15]}")
            for k in json_org_keys:
                print(f"    {k}: {str(j[k])[:80]}")
        except:
            print(f"  JSON_PARSE_FAIL")
    conn.close()

check_json_orgs()