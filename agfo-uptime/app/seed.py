#!/usr/bin/env python3
"""Load the first monitor list into an empty Uptime Kuma 2 database (service stopped).

seed.py <kuma.db> <targets.json>
Monitors belong to user 1: the account made on Kuma's own first screen. Does nothing when monitors exist.
"""
import json
import sqlite3
import sys

FIELDS = ("name", "type", "url", "hostname", "port", "interval", "retry_interval", "maxretries", "timeout",
          "accepted_statuscodes_json", "upside_down", "expiry_notification", "dns_resolve_type",
          "dns_resolve_server", "maxredirects")


def main(db, path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    con = sqlite3.connect(db)
    if con.execute("SELECT COUNT(*) FROM monitor").fetchone()[0]:
        print("[agfo-uptime] izleyiciler zaten var, liste yuklenmedi")
        return 0
    n = 0
    with con:
        for group in data["groups"]:
            cur = con.execute("INSERT INTO monitor (name, type, user_id, active, interval) VALUES (?, 'group', 1, 1, 60)",
                              (group["name"],))
            for mon in group["monitors"]:
                row = dict(group.get("defaults", {}), **mon)
                if "codes" in row:
                    row["accepted_statuscodes_json"] = json.dumps(row.pop("codes"))
                bad = set(row) - set(FIELDS)
                if bad:
                    raise SystemExit("bilinmeyen alan: %s" % ", ".join(sorted(bad)))
                keys = sorted(row)
                con.execute("INSERT INTO monitor (%s, user_id, active, parent) VALUES (%s, 1, 1, ?)"
                            % (", ".join("[%s]" % k for k in keys), ", ".join("?" * len(keys))),
                            [row[k] for k in keys] + [cur.lastrowid])
                n += 1
        for key, value in data.get("settings", {}).items():
            con.execute("DELETE FROM setting WHERE [key] = ?", (key,))
            con.execute("INSERT INTO setting ([key], value, type) VALUES (?, ?, 'general')", (key, json.dumps(value)))
    print("[agfo-uptime] %d izleyici yuklendi" % n)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
