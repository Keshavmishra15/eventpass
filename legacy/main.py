import sqlite3
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE = Path(__file__).resolve().parent.parent
(BASE / "data").mkdir(exist_ok=True)

app = FastAPI()
DB = str(BASE / "data" / "event.db")
BENEFITS = {"entry", "lunch", "kit"}


def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def setup():
    conn = get_db()
    conn.executescript("""
    -- DB 1: master list (filled in advance)
    CREATE TABLE IF NOT EXISTS attendees (
        attendee_id TEXT PRIMARY KEY, name TEXT, college TEXT);

    -- DB 2: attendance sheet (starts EMPTY, rows appear when person enters)
    CREATE TABLE IF NOT EXISTS attendance (
        s_no INTEGER PRIMARY KEY AUTOINCREMENT,
        attendee_id TEXT UNIQUE,
        name TEXT,
        entered TEXT NOT NULL DEFAULT 'yes' CHECK (entered IN ('yes','no')),
        lunch   TEXT NOT NULL DEFAULT 'no'  CHECK (lunch   IN ('yes','no')),
        kit     TEXT NOT NULL DEFAULT 'no'  CHECK (kit     IN ('yes','no')),
        entered_at TEXT DEFAULT CURRENT_TIMESTAMP);

    CREATE TABLE IF NOT EXISTS scan_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, attendee_id TEXT, benefit TEXT,
        result TEXT, message TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP);
    """)
    conn.commit()
    conn.close()


setup()


class Attendee(BaseModel):
    attendee_id: str
    name: str
    college: str = ""


class Scan(BaseModel):
    attendee_id: str
    benefit: str


@app.post("/attendees")
def add_attendee(a: Attendee):
    conn = get_db()
    conn.execute("INSERT OR REPLACE INTO attendees VALUES (?,?,?)",
                 (a.attendee_id, a.name, a.college))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/claim")
def claim(s: Scan):
    conn = get_db()
    try:
        if s.benefit not in BENEFITS:
            result, msg = "amber", "Unknown benefit"
        else:
            who = conn.execute("SELECT name FROM attendees WHERE attendee_id=?",
                               (s.attendee_id,)).fetchone()
            if who is None:
                result, msg = "amber", "Not in master list - check ID manually"
            elif s.benefit == "entry":
                try:
                    conn.execute("INSERT INTO attendance (attendee_id, name) VALUES (?,?)",
                                 (s.attendee_id, who["name"]))
                    result, msg = "green", f"{who['name']}: ENTRY OK"
                except sqlite3.IntegrityError:
                    result, msg = "red", f"{who['name']}: ALREADY ENTERED"
            else:
                # lunch / kit: allowed only if entered='yes' and not yet taken.
                cur = conn.execute(
                    f"UPDATE attendance SET {s.benefit}='yes' "
                    f"WHERE attendee_id=? AND entered='yes' AND {s.benefit}='no'",
                    (s.attendee_id,))
                if cur.rowcount == 1:
                    result, msg = "green", f"{who['name']}: {s.benefit} OK"
                else:
                    row = conn.execute("SELECT entered FROM attendance WHERE attendee_id=?",
                                       (s.attendee_id,)).fetchone()
                    if row is None or row["entered"] != "yes":
                        result, msg = "red", f"{who['name']}: NOT ENTERED - {s.benefit} blocked"
                    else:
                        result, msg = "red", f"{who['name']}: {s.benefit} ALREADY CLAIMED"
        conn.execute("INSERT INTO scan_log (attendee_id, benefit, result, message) VALUES (?,?,?,?)",
                     (s.attendee_id, s.benefit, result, msg))
        conn.commit()
        return {"result": result, "message": msg}
    finally:
        conn.close()


@app.get("/attendance")
def attendance():
    conn = get_db()
    rows = [dict(r) for r in conn.execute(
        "SELECT s_no, name, attendee_id, entered, lunch, kit FROM attendance ORDER BY s_no")]
    conn.close()
    return rows


@app.get("/blocked")
def blocked():
    conn = get_db()
    rows = [dict(r) for r in conn.execute(
        "SELECT at, attendee_id, benefit, message FROM scan_log "
        "WHERE result='red' ORDER BY id DESC LIMIT 20")]
    conn.close()
    return rows


@app.get("/stats")
def stats():
    conn = get_db()
    one = lambda q: conn.execute(q).fetchone()[0]
    out = {
        "registered": one("SELECT COUNT(*) FROM attendees"),
        "claimed": {
            "entry": one("SELECT COUNT(*) FROM attendance WHERE entered='yes'"),
            "lunch": one("SELECT COUNT(*) FROM attendance WHERE lunch='yes'"),
            "kit": one("SELECT COUNT(*) FROM attendance WHERE kit='yes'"),
        },
        "blocked_attempts": one("SELECT COUNT(*) FROM scan_log WHERE result='red'"),
    }
    conn.close()
    return out


app.mount("/", StaticFiles(directory=BASE / "legacy" / "web", html=True), name="web")