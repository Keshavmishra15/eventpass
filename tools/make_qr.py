import csv
import sqlite3
from pathlib import Path
import qrcode

BASE = Path(__file__).resolve().parent.parent
DB = BASE / "data" / "event.db"
OUT = BASE / "qr_codes"
OUT.mkdir(exist_ok=True)

conn = sqlite3.connect(DB)
conn.execute("CREATE TABLE IF NOT EXISTS attendees "
             "(attendee_id TEXT PRIMARY KEY, name TEXT, college TEXT)")

with open(BASE / "data" / "attendees.csv", newline="", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        conn.execute("INSERT OR REPLACE INTO attendees VALUES (?,?,?)",
                     (row["attendee_id"], row["name"], row["college"]))
        qrcode.make(row["attendee_id"]).save(OUT / f"{row['attendee_id']}.png")
        print("made", row["attendee_id"])

conn.commit()
conn.close()
print("Done. QR images are in the qr_codes folder.")