"""EventPass - LOCAL server (no AWS needed).

What this does
--------------
* Runs the *real* AWS Lambda code (lambda/app.py) unchanged.
* Replaces DynamoDB with an in-process fake (moto) and saves it to
  data/local_db.json after every write, so data survives restarts.
* Replaces Cognito with a simple local sign-in (pick a user / create a user).
* Serves the web/ frontend on the same port, API lives under /api.

Because the Lambda code is untouched, moving to AWS later = deploy template.yaml
and switch MODE in web/config.js to "aws".   (LOCAL USE ONLY - not secure.)
"""
import base64
import hashlib
import hmac
import importlib.util
import json
import os
import threading
import time
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

# ---- fake AWS environment (must be set before boto3 / lambda import) -------
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")
os.environ["EVENTS_TABLE"] = "EventManagementDB"
os.environ.setdefault("QR_HMAC_SECRET", "local-demo-qr-secret-change-me-0123456789")

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
DB_FILE = DATA / "local_db.json"
USERS_FILE = DATA / "local_users.json"
TOKEN_SECRET = os.environ.get("LOCAL_TOKEN_SECRET", "local-dev-token-secret")
TZ = ZoneInfo("Asia/Kolkata")
LOCK = threading.RLock()

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

_mock = mock_aws()
_mock.start()


def _create_table():
    ddb = boto3.client("dynamodb")
    attrs = ["PK", "SK"] + [f"GSI{i}{k}" for i in range(1, 5) for k in ("PK", "SK")]
    ddb.create_table(
        TableName="EventManagementDB", BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": a, "AttributeType": "S"} for a in attrs],
        KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
        GlobalSecondaryIndexes=[{
            "IndexName": f"GSI{i}",
            "KeySchema": [{"AttributeName": f"GSI{i}PK", "KeyType": "HASH"}, {"AttributeName": f"GSI{i}SK", "KeyType": "RANGE"}],
            "Projection": {"ProjectionType": "ALL"}} for i in range(1, 5)])


_create_table()

# ---- load the unchanged Lambda code ---------------------------------------
_spec = importlib.util.spec_from_file_location("eventpass_lambda", ROOT / "lambda" / "app.py")
lam = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lam)

# ---- persistence -----------------------------------------------------------


def _dec_default(v):
    if isinstance(v, Decimal):
        return int(v) if v % 1 == 0 else float(v)
    raise TypeError(type(v).__name__)


def save_db():
    items, kwargs = [], {}
    while True:
        r = lam.TABLE.scan(**kwargs)
        items.extend(r.get("Items", []))
        if "LastEvaluatedKey" not in r:
            break
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    tmp = DB_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, default=_dec_default), encoding="utf-8")
    tmp.replace(DB_FILE)


def load_db():
    if not DB_FILE.exists():
        return False
    items = json.loads(DB_FILE.read_text(encoding="utf-8"), parse_float=Decimal, parse_int=Decimal)
    with lam.TABLE.batch_writer() as bw:
        for it in items:
            bw.put_item(Item=it)
    return True


# ---- local "Cognito" -------------------------------------------------------
def read_users():
    if USERS_FILE.exists():
        return json.loads(USERS_FILE.read_text(encoding="utf-8"))
    return []


def write_users(users):
    USERS_FILE.write_text(json.dumps(users, indent=2, ensure_ascii=False), encoding="utf-8")


def hash_pw(password, salt=None):
    salt = salt or os.urandom(8).hex()
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 60000).hex()
    return f"{salt}${h}"


def check_pw(password, stored):
    try:
        salt, _ = stored.split("$")
        return hmac.compare_digest(hash_pw(password, salt), stored)
    except Exception:
        return False


def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def make_token(user):
    now = int(time.time())
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = _b64(json.dumps({"sub": user["sub"], "name": user["name"], "email": user.get("email", ""),
                               "cognito:groups": [user["role"]], "iat": now, "exp": now + 12 * 3600,
                               "iss": "local-dev"}).encode())
    sig = _b64(hmac.new(TOKEN_SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def verify_token(token):
    try:
        h, p, s = token.split(".")
        good = _b64(hmac.new(TOKEN_SECRET.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(good, s):
            return None
        claims = json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
        if claims.get("exp", 0) < time.time():
            return None
        return claims
    except Exception:
        return None


def _ctx_for(user):
    return lam.user_context({"requestContext": {"authorizer": {"jwt": {"claims": {
        "sub": user["sub"], "name": user["name"], "email": user.get("email", ""),
        "cognito:groups": [user["role"]]}}}}})


def sync_profile(user):
    """Create/refresh the user's PROFILE item (what /me does on first login)."""
    with LOCK:
        lam.profile(_ctx_for(user))


# ---- demo data -------------------------------------------------------------
DEMO_EVENT_ID = "demo-event"


def seed_demo():
    users = read_users()
    have = {u["sub"] for u in users}
    seed = [{"sub": "organiser-1", "name": "Demo Organiser", "email": "organiser@example.com", "role": "Organiser", "_pw": "Organiser@123"},
            {"sub": "volunteer-1", "name": "Demo Volunteer", "email": "volunteer@example.com", "role": "Volunteer", "_pw": "Volunteer@123"}]
    csv_path = DATA / "attendees.csv"
    if csv_path.exists():
        import csv
        with open(csv_path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                seed.append({"sub": row["attendee_id"], "name": row["name"], "role": "Attendee",
                             "email": f"{row['attendee_id'].lower()}@example.com", "college": row.get("college", ""),
                             "_pw": "Attendee@123"})
    for u in seed:
        if u["sub"] not in have:
            users.append(u)
    for u in users:  # give seed users their default password (only if they have none yet)
        if "pw" not in u:
            u["pw"] = hash_pw(u.pop("_pw", "Attendee@123"))
        u.pop("_pw", None)
    write_users(users)

    today = datetime.now(TZ).date().isoformat()
    organiser = next(u for u in users if u["sub"] == "organiser-1")
    for u in users:
        sync_profile(u)
        if u.get("college") and u["role"] == "Attendee":
            lam.TABLE.update_item(Key={"PK": f"USER#{u['sub']}", "SK": "PROFILE"},
                                  UpdateExpression="SET college=:c", ExpressionAttributeValues={":c": u["college"]})
    meta = lam.get_item(f"EVENT#{DEMO_EVENT_ID}", "META")
    stamp = lam.now_iso()
    if not meta:
        lam.TABLE.put_item(Item={
            "PK": f"EVENT#{DEMO_EVENT_ID}", "SK": "META", "entity": "EVENT", "event_id": DEMO_EVENT_ID,
            "name": "Demo Event (Archathon)", "description": "Auto-created local demo event",
            "location": "Main Auditorium", "date": today, "start_time": "00:00", "end_time": "23:59",
            "capacity": 0, "registered_count": 0, "status": "Upcoming", "timezone": "Asia/Kolkata",
            "created_by": organiser["sub"], "created_at": stamp, "updated_at": stamp,
            "GSI1PK": "EVENTS", "GSI1SK": f"{today}#{DEMO_EVENT_ID}"})
        meta = lam.get_item(f"EVENT#{DEMO_EVENT_ID}", "META")
    elif meta.get("date") != today:
        # keep the demo event "Ongoing" every day it is run
        lam.TABLE.update_item(Key={"PK": f"EVENT#{DEMO_EVENT_ID}", "SK": "META"},
                              UpdateExpression="SET #d=:d, GSI1SK=:g, updated_at=:u",
                              ExpressionAttributeNames={"#d": "date"},
                              ExpressionAttributeValues={":d": today, ":g": f"{today}#{DEMO_EVENT_ID}", ":u": stamp})
    octx = _ctx_for(organiser)
    for u in users:
        if u["role"] == "Attendee" and not lam.get_registration(DEMO_EVENT_ID, u["sub"], "GENERAL"):
            lam.register_attendee(octx, DEMO_EVENT_ID, {"attendee_id": u["sub"], "name": u["name"],
                                                       "email": u.get("email", ""), "college": u.get("college", "")})
        if u["role"] == "Volunteer" and not lam.get_item(f"EVENT#{DEMO_EVENT_ID}", f"VOLUNTEER#{u['sub']}"):
            lam.assign_volunteer(octx, DEMO_EVENT_ID, {"volunteer_id": u["sub"]})


def startup():
    load_db()
    seed_demo()
    save_db()


# ---- FastAPI ---------------------------------------------------------------
from fastapi import FastAPI, Request, Response  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

app = FastAPI(title="EventPass local")
startup()


def _claims(request):
    auth = request.headers.get("authorization", "")
    return verify_token(auth[7:]) if auth.lower().startswith("bearer ") else None


def _new_user(name, email, role, password):
    name, email = str(name or "").strip()[:120], str(email or "").strip().lower()[:254]
    if not name or "@" not in email:
        return None, "Name and a valid email are required"
    if len(str(password or "")) < 6:
        return None, "Password must be at least 6 characters"
    if role not in ("Organiser", "Volunteer", "Attendee"):
        return None, "Invalid role"
    with LOCK:
        users = read_users()
        if any(u["email"].lower() == email for u in users):
            return None, "An account with this email already exists"
        user = {"sub": f"{role.lower()}-{uuid.uuid4().hex[:6]}", "name": name, "email": email,
                "role": role, "pw": hash_pw(password)}
        users.append(user)
        write_users(users)
        sync_profile(user)
        save_db()
    return user, None


def _public(u):
    return {k: u.get(k, "") for k in ("sub", "name", "email", "role")}


@app.post("/api/local/login")
async def local_login(request: Request):
    body = await request.json()
    email = str(body.get("email") or "").strip().lower()
    user = next((u for u in read_users() if u["email"].lower() == email), None)
    if not user or not check_pw(str(body.get("password") or ""), user.get("pw", "")):
        return JSONResponse({"message": "Incorrect email or password"}, status_code=401)
    with LOCK:
        sync_profile(user)
        save_db()
    token = make_token(user)
    return {"user": _public(user), "id_token": token, "access_token": token, "expires_in": 12 * 3600}


@app.post("/api/local/signup")
async def local_signup(request: Request):
    """Public self-registration - always creates an *Attendee*."""
    body = await request.json()
    user, err = _new_user(body.get("name"), body.get("email"), "Attendee", body.get("password"))
    if err:
        return JSONResponse({"message": err}, status_code=400)
    token = make_token(user)
    return {"user": _public(user), "id_token": token, "access_token": token, "expires_in": 12 * 3600}


@app.get("/api/local/users")
def local_users(request: Request):
    c = _claims(request)
    if not c or "Organiser" not in c.get("cognito:groups", []):
        return JSONResponse({"message": "Organiser access required"}, status_code=403)
    return {"users": [_public(u) for u in read_users()]}


@app.post("/api/local/users")
async def local_create_user(request: Request):
    """Organiser creates an account with any role (like adding a user in the Cognito console)."""
    c = _claims(request)
    if not c or "Organiser" not in c.get("cognito:groups", []):
        return JSONResponse({"message": "Organiser access required"}, status_code=403)
    body = await request.json()
    user, err = _new_user(body.get("name"), body.get("email"), body.get("role"), body.get("password"))
    if err:
        return JSONResponse({"message": err}, status_code=400)
    return {"user": _public(user)}


@app.post("/api/local/reset")
def local_reset(request: Request):
    """Wipe everything and re-seed the demo data (Organiser only)."""
    c = _claims(request)
    if not c or "Organiser" not in c.get("cognito:groups", []):
        return JSONResponse({"message": "Organiser access required"}, status_code=403)
    with LOCK:
        kwargs = {}
        for it in lam.TABLE.scan(**kwargs).get("Items", []):
            lam.TABLE.delete_item(Key={"PK": it["PK"], "SK": it["SK"]})
        USERS_FILE.unlink(missing_ok=True)
        seed_demo()
        save_db()
    return {"ok": True}


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"])
async def api(path: str, request: Request):
    raw_path = "/" + path
    claims = None
    auth = request.headers.get("authorization", "")
    if raw_path != "/health":
        claims = verify_token(auth[7:]) if auth.lower().startswith("bearer ") else None
        if not claims:  # what API Gateway's JWT authorizer would answer
            return JSONResponse({"message": "Unauthorized"}, status_code=401)
    body = (await request.body()).decode("utf-8") or None
    event = {"rawPath": raw_path, "queryStringParameters": dict(request.query_params) or None, "body": body,
             "requestContext": {"http": {"method": request.method},
                                "authorizer": {"jwt": {"claims": claims or {}}}}}
    with LOCK:
        res = lam.handler(event, None)
        if request.method != "GET" or raw_path == "/me":
            save_db()
    return Response(content=res["body"], status_code=res["statusCode"], media_type="application/json",
                    headers={"Cache-Control": "no-store"})


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
