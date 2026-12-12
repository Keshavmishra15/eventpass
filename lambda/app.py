"""AWS Lambda API for Event Check-in and Attendance Tracker.

Single-table DynamoDB design. Authentication is enforced by the API Gateway
JWT authorizer; role checks are repeated here using verified JWT claims.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

TABLE_NAME = os.environ.get("EVENTS_TABLE") or os.environ.get("TABLE_NAME")
QR_SECRET = os.environ.get("QR_HMAC_SECRET", "")
TABLE = boto3.resource("dynamodb").Table(TABLE_NAME) if TABLE_NAME else None
# Transactions below send hand-built DynamoDB JSON ({"S": ...}), so they need the
# plain low-level client. (TABLE.meta.client auto-converts Python types and would
# double-encode these values.)
DDB = boto3.client("dynamodb") if TABLE_NAME else None
BENEFITS = {"entry", "lunch", "kit"}
ROLES = {"Organiser", "Volunteer", "Attendee"}


def _json_default(value):
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def reply(status, body):
    return {"statusCode": status, "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
            "body": json.dumps(body, default=_json_default)}


def body_of(event):
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return None


def claims_of(event):
    return (((event.get("requestContext") or {}).get("authorizer") or {}).get("jwt") or {}).get("claims") or {}


def user_context(event):
    claims = claims_of(event)
    sub = claims.get("sub")
    groups = claims.get("cognito:groups", [])
    if isinstance(groups, str):
        try:
            groups = json.loads(groups)
        except ValueError:
            # API Gateway HTTP APIs can deliver list claims as "[Organiser Volunteer]"
            groups = [g for g in re.split(r"[\s,]+", groups.strip("[] ")) if g]
    if not isinstance(groups, list):
        groups = []
    return {"sub": sub, "email": claims.get("email", ""), "name": claims.get("name") or claims.get("cognito:username") or claims.get("email", ""),
            "roles": groups, "claims": claims}


def require_user(ctx):
    if not ctx.get("sub"):
        raise PermissionError("Authentication required")


def require_role(ctx, *roles):
    require_user(ctx)
    if not set(ctx.get("roles", [])).intersection(roles):
        raise PermissionError("You do not have permission to perform this action")


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean(value, max_len=200):
    return str(value or "").strip()[:max_len]


def get_item(pk, sk):
    result = TABLE.get_item(Key={"PK": pk, "SK": sk}, ConsistentRead=True)
    return result.get("Item")


def query_pk(pk, prefix=None, limit=500):
    kwargs = {"KeyConditionExpression": Key("PK").eq(pk), "Limit": limit}
    if prefix:
        kwargs["KeyConditionExpression"] &= Key("SK").begins_with(prefix)
    items = []
    while True:
        result = TABLE.query(**kwargs)
        items.extend(result.get("Items", []))
        if not result.get("LastEvaluatedKey") or len(items) >= limit:
            break
        kwargs["ExclusiveStartKey"] = result["LastEvaluatedKey"]
    return items[:limit]


def audit(event_id, actor, action, details=None, result="success"):
    stamp = now_iso()
    TABLE.put_item(Item={"PK": f"EVENT#{event_id or 'SYSTEM'}", "SK": f"LOG#{stamp}#{uuid.uuid4()}",
                         "entity": "AUDIT_LOG", "actor_id": actor, "action": action,
                         "result": result, "details": details or {}, "created_at": stamp})


def profile(ctx):
    item = get_item(f"USER#{ctx['sub']}", "PROFILE")
    # Role comes only from API Gateway-verified Cognito group claims, never request JSON.
    role = next((r for r in ctx["roles"] if r in ROLES), (item or {}).get("role", "Attendee"))
    name = ctx["name"] or (item or {}).get("name", "")
    email = ctx["email"] or (item or {}).get("email", "")
    stamp = (item or {}).get("created_at", now_iso())
    updated = {"PK": f"USER#{ctx['sub']}", "SK": "PROFILE", "entity": "USER", "user_id": ctx["sub"],
               "name": name, "email": email, "college": (item or {}).get("college", ""), "role": role, "created_at": stamp,
               "GSI4PK": "USERS", "GSI4SK": f"{role}#{name.lower()}#{ctx['sub']}"}
    TABLE.put_item(Item=updated)
    return updated


def make_qr_payload(attendee_id):
    if not QR_SECRET:
        raise RuntimeError("QR_HMAC_SECRET is not configured")
    raw = clean(attendee_id, 128).encode()
    token = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    sig = hmac.new(QR_SECRET.encode(), token.encode(), hashlib.sha256).hexdigest()
    return f"EV1.{token}.{sig}"


def verify_qr(payload):
    if not QR_SECRET or not isinstance(payload, str):
        return None
    parts = payload.split(".")
    if len(parts) != 3 or parts[0] != "EV1":
        return None
    expected = hmac.new(QR_SECRET.encode(), parts[1].encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, parts[2]):
        return None
    try:
        aid = base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)).decode()
        return aid if aid and len(aid) <= 128 else None
    except Exception:
        return None


def event_item(event_id):
    item = get_item(f"EVENT#{event_id}", "META")
    if not item or item.get("status") == "Cancelled":
        return item
    try:
        tz = ZoneInfo(item.get("timezone") or "Asia/Kolkata")
        now = datetime.now(tz)
        event_date = datetime.strptime(item.get("date", ""), "%Y-%m-%d").date()
        if event_date < now.date():
            item["status"] = "Completed"
        elif event_date > now.date():
            item["status"] = "Upcoming"
        else:
            start = item.get("start_time") or "00:00"
            end = item.get("end_time") or "23:59"
            current = now.strftime("%H:%M")
            item["status"] = "Upcoming" if current < start else ("Completed" if current > end else "Ongoing")
    except Exception:
        pass
    return item


def get_registration(event_id, attendee_id, session_id):
    return get_item(f"EVENT#{event_id}", f"REG#{attendee_id}#{session_id}")


def create_event(ctx, body):
    require_role(ctx, "Organiser")
    name = clean(body.get("name"), 120)
    date = clean(body.get("date"), 10)
    if not name or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        return reply(400, {"message": "Event name and date (YYYY-MM-DD) are required"})
    try:
        datetime.strptime(date, "%Y-%m-%d")
        capacity = int(body.get("capacity") or 0)
        if capacity < 0: raise ValueError("capacity")
    except ValueError:
        return reply(400, {"message": "Date must be valid and capacity must be zero or a positive integer"})
    eid = str(uuid.uuid4())
    stamp = now_iso()
    item = {"PK": f"EVENT#{eid}", "SK": "META", "entity": "EVENT", "event_id": eid,
            "name": name, "description": clean(body.get("description"), 2000), "location": clean(body.get("location"), 250),
            "date": date, "start_time": clean(body.get("start_time"), 10), "end_time": clean(body.get("end_time"), 10),
            "capacity": capacity, "registered_count": 0, "status": "Upcoming",
            "timezone": clean(body.get("timezone") or "Asia/Kolkata", 64), "created_by": ctx["sub"],
            "created_at": stamp, "updated_at": stamp, "GSI1PK": "EVENTS", "GSI1SK": f"{date}#{eid}"}
    TABLE.put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
    audit(eid, ctx["sub"], "EVENT_CREATED", {"name": name})
    return reply(201, {"event": item})


def list_events(ctx):
    require_user(ctx)
    if "Organiser" in ctx["roles"]:
        # Event records are indexed by date; scan is deliberately avoided by GSI1.
        result = TABLE.query(IndexName="GSI1", KeyConditionExpression=Key("GSI1PK").eq("EVENTS"), Limit=500)
        return reply(200, {"events": [event_item(x.get("event_id", "")) for x in result.get("Items", []) if x.get("event_id")]})
    if "Volunteer" in ctx["roles"]:
        result = TABLE.query(IndexName="GSI1", KeyConditionExpression=Key("GSI1PK").eq(f"VOLUNTEER#{ctx['sub']}"), Limit=500)
        ids = {x.get("event_id") for x in result.get("Items", [])}
        return reply(200, {"events": [event_item(eid) for eid in ids if eid and event_item(eid)]})
    # Attendees see only their registrations.
    result = TABLE.query(IndexName="GSI2", KeyConditionExpression=Key("GSI2PK").eq(f"USER#{ctx['sub']}"), Limit=500)
    ids = {x.get("event_id") for x in result.get("Items", []) if x.get("entity") == "REGISTRATION"}
    return reply(200, {"events": [event_item(eid) for eid in ids if eid and event_item(eid)]})


def add_session(ctx, event_id, body):
    require_role(ctx, "Organiser")
    if not event_item(event_id):
        return reply(404, {"message": "Event not found"})
    name = clean(body.get("name"), 120)
    if not name:
        return reply(400, {"message": "Session name is required"})
    sid = str(uuid.uuid4())
    item = {"PK": f"EVENT#{event_id}", "SK": f"SESSION#{sid}", "entity": "SESSION", "event_id": event_id,
            "session_id": sid, "name": name, "start_time": clean(body.get("start_time"), 10),
            "end_time": clean(body.get("end_time"), 10), "created_at": now_iso()}
    TABLE.put_item(Item=item)
    return reply(201, {"session": item})


def register_attendee(ctx, event_id, body):
    require_role(ctx, "Organiser")
    ev = event_item(event_id)
    if not ev:
        return reply(404, {"message": "Event not found"})
    if ev.get("status") in {"Cancelled", "Completed"}:
        return reply(409, {"message": "Registration is closed for this event"})
    aid = clean(body.get("attendee_id"), 128)
    if not aid:
        return reply(400, {"message": "attendee_id is required"})
    user = get_item(f"USER#{aid}", "PROFILE")
    if user and user.get("role") not in {"Attendee", None}:
        return reply(409, {"message": "This Cognito user is not an attendee account"})
    # Attendee profile data is stored in the same application table as organiser/volunteer profiles.
    name = clean(body.get("name") or (user or {}).get("name"), 120)
    email = clean(body.get("email") or (user or {}).get("email"), 254)
    college = clean(body.get("college") or (user or {}).get("college"), 120)
    if not name:
        return reply(400, {"message": "Attendee name is required"})
    TABLE.put_item(Item={"PK": f"USER#{aid}", "SK": "PROFILE", "entity": "USER", "user_id": aid,
                         "name": name, "email": email, "college": college, "role": "Attendee", "created_at": (user or {}).get("created_at", now_iso()),
                         "GSI4PK": "USERS", "GSI4SK": f"Attendee#{name.lower()}#{aid}"})
    session_id = clean(body.get("session_id") or "GENERAL", 128)
    if session_id != "GENERAL" and not get_item(f"EVENT#{event_id}", f"SESSION#{session_id}"):
        return reply(400, {"message": "Session ID does not belong to this event"})
    sk = f"REG#{aid}#{session_id}"
    reg = {"PK": f"EVENT#{event_id}", "SK": sk, "entity": "REGISTRATION", "event_id": event_id,
           "attendee_id": aid, "session_id": session_id, "name": name, "email": email, "college": college, "registered_at": now_iso(),
           "GSI2PK": f"USER#{aid}", "GSI2SK": f"REG#{ev.get('date', '')}#{event_id}#{session_id}"}
    try:
        client = DDB
        client.transact_write_items(TransactItems=[
            {"Put": {"TableName": TABLE.name, "Item": {k: _av(v) for k, v in reg.items()},
                     "ConditionExpression": "attribute_not_exists(PK) AND attribute_not_exists(SK)"}},
            {"Update": {"TableName": TABLE.name,
                        "Key": {"PK": {"S": f"EVENT#{event_id}"}, "SK": {"S": "META"}},
                        "UpdateExpression": "SET registered_count = if_not_exists(registered_count, :zero) + :one",
                        "ConditionExpression": "attribute_exists(PK) AND (#capacity = :zero OR registered_count < #capacity)",
                        "ExpressionAttributeNames": {"#capacity": "capacity"},
                        "ExpressionAttributeValues": {":zero": {"N": "0"}, ":one": {"N": "1"}}}}
        ])
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "TransactionCanceledException":
            return reply(409, {"message": "Already registered or event capacity has been reached"})
        raise
    return reply(201, {"registration": reg, "qr_payload": make_qr_payload(aid)})


def assign_volunteer(ctx, event_id, body):
    require_role(ctx, "Organiser")
    if not event_item(event_id):
        return reply(404, {"message": "Event not found"})
    volunteer_id = clean(body.get("volunteer_id"), 128)
    if not volunteer_id:
        return reply(400, {"message": "volunteer_id is required"})
    volunteer = get_item(f"USER#{volunteer_id}", "PROFILE")
    if not volunteer or volunteer.get("role") != "Volunteer":
        return reply(400, {"message": "User must have the Volunteer role in Cognito and DynamoDB"})
    TABLE.put_item(Item={"PK": f"EVENT#{event_id}", "SK": f"VOLUNTEER#{volunteer_id}",
                         "entity": "VOLUNTEER_ASSIGNMENT", "event_id": event_id, "volunteer_id": volunteer_id,
                         "GSI1PK": f"VOLUNTEER#{volunteer_id}", "GSI1SK": f"EVENT#{event_id}"})
    return reply(201, {"ok": True})


def scan(ctx, body):
    require_role(ctx, "Organiser", "Volunteer")
    payload = clean(body.get("qr_payload"), 1024)
    event_id = clean(body.get("event_id"), 128)
    session_id = clean(body.get("session_id") or "GENERAL", 128)
    benefit = clean(body.get("benefit") or "entry", 20).lower()
    if not event_id or benefit not in BENEFITS:
        return reply(400, {"result": "amber", "message": "Event and valid benefit are required"})
    if payload:
        aid = verify_qr(payload)
        if not aid:
            audit(event_id, ctx["sub"], "QR_REJECTED", {"benefit": benefit}, "rejected")
            return reply(200, {"result": "red", "message": "Invalid QR signature"})
    else:
        aid = clean(body.get("attendee_id"), 128)
    if not aid:
        return reply(400, {"result": "amber", "message": "Attendee ID or signed QR pass is required"})
    ev = event_item(event_id)
    if not ev or ev.get("status") == "Cancelled":
        return reply(404, {"result": "amber", "message": "Event not found or cancelled"})
    if ev.get("status") != "Ongoing":
        return reply(200, {"result": "amber", "message": f"Event is {ev.get('status', 'not active')}; check-in is not open"})
    if "Volunteer" in ctx["roles"] and "Organiser" not in ctx["roles"]:
        assigned = TABLE.query(IndexName="GSI1", KeyConditionExpression=Key("GSI1PK").eq(f"VOLUNTEER#{ctx['sub']}"), Limit=500).get("Items", [])
        if event_id not in {x.get("event_id") for x in assigned}:
            raise PermissionError("Event is not assigned to this volunteer")
    reg = get_registration(event_id, aid, session_id)
    if not reg:
        audit(event_id, ctx["sub"], "SCAN_REJECTED", {"attendee_id": aid, "benefit": benefit, "reason": "not_registered"}, "rejected")
        return reply(200, {"result": "red", "message": "Attendee is not registered for this event/session"})
    stamp = now_iso()
    att_pk, att_sk = f"EVENT#{event_id}", f"ATT#{aid}#{session_id}"
    event_attendance_sk = f"ATT_EVENT#{aid}"
    claim_scope = session_id if benefit == "entry" else "EVENT"
    claim_sk = f"CLAIM#{aid}#{claim_scope}#{benefit}"
    client = DDB
    if benefit == "entry":
        att_item = {"PK": att_pk, "SK": att_sk, "entity": "ATTENDANCE", "event_id": event_id,
                    "attendee_id": aid, "session_id": session_id, "name": reg.get("name", ""),
                    "checked_in_at": stamp, "date": ev.get("date", stamp[:10]),
                    "GSI2PK": f"USER#{aid}", "GSI2SK": f"ATT#{ev.get('date', stamp[:10])}#{event_id}#{session_id}",
                    "GSI3PK": f"DAY#{ev.get('date', stamp[:10])}", "GSI3SK": f"EVENT#{event_id}#ATT#{aid}#{session_id}"}
        claim_item = {"PK": att_pk, "SK": claim_sk, "entity": "CLAIM", "event_id": event_id,
                      "attendee_id": aid, "session_id": session_id, "benefit": benefit, "claimed_at": stamp}
        try:
            client.transact_write_items(TransactItems=[
                {"Put": {"TableName": TABLE.name, "Item": {k: _av(v) for k, v in att_item.items()},
                         "ConditionExpression": "attribute_not_exists(PK) AND attribute_not_exists(SK)"}},
                {"Put": {"TableName": TABLE.name, "Item": {k: _av(v) for k, v in claim_item.items()},
                         "ConditionExpression": "attribute_not_exists(PK) AND attribute_not_exists(SK)"}},
                {"Update": {"TableName": TABLE.name,
                    "Key": {"PK": {"S": att_pk}, "SK": {"S": event_attendance_sk}},
                    "UpdateExpression": "SET #entity=:entity, event_id=:event_id, attendee_id=:aid, #date=:date, first_checked_in_at=if_not_exists(first_checked_in_at,:stamp), last_checked_in_at=:stamp, GSI2PK=:user_pk, GSI2SK=:user_sk, GSI3PK=:day_pk, GSI3SK=:day_sk",
                    "ExpressionAttributeNames": {"#entity": "entity", "#date": "date"},
                    "ExpressionAttributeValues": {":entity": {"S": "ATTENDANCE_EVENT"}, ":event_id": {"S": event_id},
                        ":aid": {"S": aid}, ":date": {"S": ev.get("date", stamp[:10])}, ":stamp": {"S": stamp},
                        ":user_pk": {"S": f"USER#{aid}"}, ":user_sk": {"S": f"ATT#{ev.get('date', stamp[:10])}#{event_id}#EVENT"},
                        ":day_pk": {"S": f"DAY#{ev.get('date', stamp[:10])}"}, ":day_sk": {"S": f"EVENT#{event_id}#ATT#{aid}#EVENT"}}}}
            ])
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "TransactionCanceledException":
                audit(event_id, ctx["sub"], "SCAN_REJECTED", {"attendee_id": aid, "benefit": benefit, "reason": "duplicate_entry"}, "rejected")
                return reply(200, {"result": "red", "message": f"{reg.get('name', aid)}: already checked in"})
            raise
        audit(event_id, ctx["sub"], "ENTRY_ACCEPTED", {"attendee_id": aid, "session_id": session_id, "manual_id_entry": not bool(payload)})
        return reply(200, {"result": "green", "message": f"{reg.get('name', aid)}: ENTRY OK"})
    # Benefits require an existing attendance record and can only be claimed once.
    try:
        client.transact_write_items(TransactItems=[
            {"ConditionCheck": {"TableName": TABLE.name, "Key": {"PK": {"S": att_pk}, "SK": {"S": event_attendance_sk}},
                                 "ConditionExpression": "attribute_exists(PK) AND attribute_exists(SK)"}},
            {"Put": {"TableName": TABLE.name, "Item": {k: _av(v) for k, v in {
                "PK": att_pk, "SK": claim_sk, "entity": "CLAIM", "event_id": event_id, "attendee_id": aid,
                "session_id": session_id, "benefit": benefit, "claimed_at": stamp}.items()},
                "ConditionExpression": "attribute_not_exists(PK) AND attribute_not_exists(SK)"}}
        ])
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "TransactionCanceledException":
            has_att = get_item(att_pk, event_attendance_sk)
            if not has_att:
                audit(event_id, ctx["sub"], "SCAN_REJECTED", {"attendee_id": aid, "benefit": benefit, "reason": "not_entered"}, "rejected")
                return reply(200, {"result": "red", "message": "NOT ENTERED - benefit claim blocked"})
            audit(event_id, ctx["sub"], "SCAN_REJECTED", {"attendee_id": aid, "benefit": benefit, "reason": "duplicate_claim"}, "rejected")
            return reply(200, {"result": "red", "message": f"{benefit.upper()} ALREADY CLAIMED"})
        raise
    audit(event_id, ctx["sub"], "BENEFIT_CLAIMED", {"attendee_id": aid, "benefit": benefit})
    return reply(200, {"result": "green", "message": f"{reg.get('name', aid)}: {benefit.upper()} OK"})


def _av(value):
    if isinstance(value, bool): return {"BOOL": value}
    if isinstance(value, Decimal): return {"N": str(value)}
    if isinstance(value, int): return {"N": str(value)}
    if isinstance(value, float): return {"N": str(value)}
    if isinstance(value, dict): return {"M": {k: _av(v) for k, v in value.items()}}
    if isinstance(value, list): return {"L": [_av(v) for v in value]}
    return {"S": str(value)}


def stats(ctx):
    require_role(ctx, "Organiser")
    events = list_events(ctx)
    # Build from the date-indexed event list, then query each event partition.
    evs = json.loads(events["body"]).get("events", [])
    directory = TABLE.query(IndexName="GSI4", KeyConditionExpression=Key("GSI4PK").eq("USERS"), Limit=1000).get("Items", [])
    total_users = len(directory)
    total_attendees = sum(u.get("role") == "Attendee" for u in directory)
    total_volunteers = sum(u.get("role") == "Volunteer" for u in directory)
    total_registered = total_entries = total_lunch = total_kit = 0
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    ongoing = upcoming = completed = today_entries = 0
    blocked = 0
    for ev in evs:
        eid = ev["event_id"]
        records = query_pk(f"EVENT#{eid}")
        regs = [x for x in records if x.get("entity") == "REGISTRATION"]
        atts = [x for x in records if x.get("entity") == "ATTENDANCE"]
        claims = [x for x in records if x.get("entity") == "CLAIM"]
        event_attendees = [x for x in records if x.get("entity") == "ATTENDANCE_EVENT"]
        total_registered += len({x.get("attendee_id") for x in regs})
        total_entries += len(event_attendees)
        total_lunch += sum(x.get("benefit") == "lunch" for x in claims)
        total_kit += sum(x.get("benefit") == "kit" for x in claims)
        if ev.get("date") == today: today_entries += len(event_attendees)
        status = ev.get("status")
        if status == "Ongoing": ongoing += 1
        elif status == "Completed": completed += 1
        elif status == "Upcoming": upcoming += 1
        blocked += sum(x.get("entity") == "AUDIT_LOG" and x.get("result") == "rejected" for x in records)
    return reply(200, {"total_users": total_users, "total_attendees": total_attendees, "total_volunteers": total_volunteers,
                       "total_events": len(evs), "ongoing_events": ongoing, "upcoming_events": upcoming,
                       "completed_events": completed, "registered": total_registered, "attended": total_entries,
                       "today_attendance": today_entries, "attendance_percentage": round(total_entries * 100 / total_registered) if total_registered else 0,
                       "claimed": {"entry": total_entries, "lunch": total_lunch, "kit": total_kit}, "blocked_attempts": blocked})


def my_attendance(ctx):
    require_role(ctx, "Attendee")
    result = TABLE.query(IndexName="GSI2", KeyConditionExpression=Key("GSI2PK").eq(f"USER#{ctx['sub']}") & Key("GSI2SK").begins_with("ATT#"), Limit=500)
    items = [x for x in result.get("Items", []) if x.get("entity") == "ATTENDANCE"]
    for item in items:
        ev = event_item(item.get("event_id", "")) or {}
        item["event_name"] = ev.get("name", "Event")
    return reply(200, {"attendance": items})


def my_progress(ctx, date):
    require_role(ctx, "Attendee")
    result = TABLE.query(IndexName="GSI2", KeyConditionExpression=Key("GSI2PK").eq(f"USER#{ctx['sub']}") & Key("GSI2SK").begins_with(f"REG#{date}"), Limit=500)
    regs = result.get("Items", [])
    atts = TABLE.query(IndexName="GSI2", KeyConditionExpression=Key("GSI2PK").eq(f"USER#{ctx['sub']}") & Key("GSI2SK").begins_with(f"ATT#{date}"), Limit=500).get("Items", [])
    total = len({x.get("event_id") for x in regs})
    attended = len({x.get("event_id") for x in atts if x.get("entity") == "ATTENDANCE_EVENT"})
    return reply(200, {"date": date, "registered": total, "attended": attended, "remaining": max(0, total-attended),
                       "percentage": round(attended*100/total) if total else 0})


def attendees_for_event(ctx, event_id):
    require_role(ctx, "Organiser", "Volunteer")
    if "Volunteer" in ctx["roles"] and "Organiser" not in ctx["roles"]:
        assigned = TABLE.query(IndexName="GSI1", KeyConditionExpression=Key("GSI1PK").eq(f"VOLUNTEER#{ctx['sub']}"), Limit=500).get("Items", [])
        if event_id not in {x.get("event_id") for x in assigned}:
            raise PermissionError("Event is not assigned to this volunteer")
    ev = event_item(event_id)
    if not ev: return reply(404, {"message": "Event not found"})
    records = query_pk(f"EVENT#{event_id}")
    regs = [x for x in records if x.get("entity") == "REGISTRATION"]
    atts = {x.get("attendee_id") + "#" + x.get("session_id"): x for x in records if x.get("entity") == "ATTENDANCE"}
    claims = {(x.get("attendee_id"), x.get("benefit")) for x in records if x.get("entity") == "CLAIM"}
    out = []
    for r in regs:
        a = atts.get(r["attendee_id"] + "#" + r["session_id"])
        out.append({"name": r.get("name"), "attendee_id": r.get("attendee_id"), "session_id": r.get("session_id"),
                    "registered_at": r.get("registered_at"), "entered": bool(a), "checked_in_at": (a or {}).get("checked_in_at"),
                    "lunch": (r["attendee_id"], "lunch") in claims,
                    "kit": (r["attendee_id"], "kit") in claims})
    return reply(200, {"event": ev, "attendees": out})


def route(event, ctx, body):
    method = event.get("requestContext", {}).get("http", {}).get("method") or event.get("httpMethod", "GET")
    path = event.get("rawPath") or event.get("path", "/")
    params = event.get("pathParameters") or {}
    qs = event.get("queryStringParameters") or {}
    if path == "/health": return reply(200, {"ok": True})
    if path == "/me" and method == "GET":
        require_user(ctx); return reply(200, {"profile": profile(ctx)})
    if path == "/me" and method == "PATCH":
        require_user(ctx)
        current = profile(ctx)
        name = clean(body.get("name") or current.get("name"), 120)
        college = clean(body.get("college") or current.get("college"), 120)
        TABLE.update_item(Key={"PK": f"USER#{ctx['sub']}", "SK": "PROFILE"},
                          UpdateExpression="SET #name=:name, college=:college, GSI4SK=:gsi",
                          ExpressionAttributeNames={"#name": "name"},
                          ExpressionAttributeValues={":name": name, ":college": college,
                              ":gsi": f"{current.get('role', 'Attendee')}#{name.lower()}#{ctx['sub']}"})
        return reply(200, {"profile": get_item(f"USER#{ctx['sub']}", "PROFILE")})
    if path == "/qr" and method == "GET":
        require_role(ctx, "Attendee"); return reply(200, {"attendee_id": ctx["sub"], "qr_payload": make_qr_payload(ctx["sub"])})
    if path == "/events" and method == "GET": return list_events(ctx)
    if path == "/events" and method == "POST": return create_event(ctx, body)
    if path == "/stats" and method == "GET": return stats(ctx)
    if path == "/me/attendance" and method == "GET": return my_attendance(ctx)
    if path == "/me/progress" and method == "GET": return my_progress(ctx, clean(qs.get("date") or datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(), 10))
    if path == "/scan" and method == "POST": return scan(ctx, body)
    if path == "/attendees" and method == "GET":
        require_role(ctx, "Organiser"); q = clean(qs.get("q"), 100).lower()
        result = TABLE.query(IndexName="GSI4", KeyConditionExpression=Key("GSI4PK").eq("USERS"), Limit=500)
        users = result.get("Items", [])
        return reply(200, {"attendees": [u for u in users if u.get("role") == "Attendee" and (not q or q in u.get("name", "").lower() or q in u.get("email", "").lower() or q in u.get("user_id", "").lower())]})
    if path.startswith("/attendees/") and method == "GET":
        require_role(ctx, "Organiser")
        attendee_id = path.split("/")[2]
        user = get_item(f"USER#{attendee_id}", "PROFILE")
        if not user: return reply(404, {"message": "Attendee not found"})
        rows = TABLE.query(IndexName="GSI2", KeyConditionExpression=Key("GSI2PK").eq(f"USER#{attendee_id}"), Limit=500).get("Items", [])
        for row in rows:
            if row.get("event_id"):
                ev = event_item(row["event_id"]) or {}
                row["event_name"] = ev.get("name", "Event")
        return reply(200, {"profile": user, "records": rows})
    if path.startswith("/attendees/") and method == "PATCH":
        require_role(ctx, "Organiser")
        attendee_id = path.split("/")[2]
        user = get_item(f"USER#{attendee_id}", "PROFILE")
        if not user or user.get("role") != "Attendee": return reply(404, {"message": "Attendee not found"})
        name = clean(body.get("name") or user.get("name"), 120)
        email = clean(body.get("email") or user.get("email"), 254)
        college = clean(body.get("college") or user.get("college"), 120)
        TABLE.update_item(Key={"PK": f"USER#{attendee_id}", "SK": "PROFILE"},
                          UpdateExpression="SET #name=:name, email=:email, college=:college, GSI4SK=:gsi",
                          ExpressionAttributeNames={"#name": "name"},
                          ExpressionAttributeValues={":name": name, ":email": email, ":college": college,
                              ":gsi": f"Attendee#{name.lower()}#{attendee_id}"})
        return reply(200, {"ok": True})
    if path == "/attendees" and method == "POST":
        require_role(ctx, "Organiser"); return reply(501, {"message": "Create the Cognito attendee account first, then register it to an event."})
    if path.startswith("/events/"):
        event_id = params.get("eventId") or path.split("/")[2]
        if path.endswith("/sessions") and method == "POST": return add_session(ctx, event_id, body)
        if path.endswith("/volunteers") and method == "POST": return assign_volunteer(ctx, event_id, body)
        if path.endswith("/registrations") and method == "POST": return register_attendee(ctx, event_id, body)
        if path.endswith("/registrations") and method == "GET":
            require_role(ctx, "Organiser", "Volunteer"); return attendees_for_event(ctx, event_id)
        if path.endswith("/attendance") and method == "GET": return attendees_for_event(ctx, event_id)
        if method == "GET":
            require_user(ctx); ev = event_item(event_id)
            return reply(200, {"event": ev, "sessions": [x for x in query_pk(f"EVENT#{event_id}", "SESSION#")]}) if ev else reply(404, {"message": "Event not found"})
        if method == "DELETE":
            require_role(ctx, "Organiser")
            ev = event_item(event_id)
            if not ev: return reply(404, {"message": "Event not found"})
            TABLE.update_item(Key={"PK": f"EVENT#{event_id}", "SK": "META"},
                              UpdateExpression="SET #status=:cancelled, updated_at=:updated",
                              ExpressionAttributeNames={"#status": "status"},
                              ExpressionAttributeValues={":cancelled": "Cancelled", ":updated": now_iso()})
            audit(event_id, ctx["sub"], "EVENT_CANCELLED")
            return reply(200, {"ok": True, "status": "Cancelled"})
        if method in {"PATCH", "PUT"}:
            require_role(ctx, "Organiser")
            ev = event_item(event_id)
            if not ev: return reply(404, {"message": "Event not found"})
            allowed = {k: body[k] for k in ("name", "description", "location", "date", "start_time", "end_time", "capacity", "status") if k in body}
            if "date" in allowed:
                allowed["GSI1SK"] = f"{allowed['date']}#{event_id}"
            if not allowed: return reply(400, {"message": "No supported fields supplied"})
            expr = "SET " + ", ".join(f"#{k}=:{k}" for k in allowed) + ", updated_at=:updated"
            names = {f"#{k}": k for k in allowed}; vals = {f":{k}": v for k,v in allowed.items()}; vals[":updated"] = now_iso()
            TABLE.update_item(Key={"PK": f"EVENT#{event_id}", "SK": "META"}, UpdateExpression=expr, ExpressionAttributeNames=names, ExpressionAttributeValues=vals)
            return reply(200, {"ok": True})
    return reply(404, {"message": "Route not found"})


def handler(event, context):
    if not TABLE:
        return reply(500, {"message": "EVENTS_TABLE is not configured"})
    body = body_of(event)
    if body is None:
        return reply(400, {"message": "Request body must be valid JSON"})
    ctx = user_context(event)
    try:
        return route(event, ctx, body)
    except PermissionError as exc:
        return reply(401 if str(exc) == "Authentication required" else 403, {"message": str(exc)})
    except ClientError as exc:
        print(json.dumps({"level": "ERROR", "error": exc.response.get("Error", {}), "request_id": getattr(context, "aws_request_id", "") }))
        return reply(500, {"message": "A database operation failed"})
    except Exception as exc:
        print(json.dumps({"level": "ERROR", "message": str(exc), "request_id": getattr(context, "aws_request_id", "") }))
        return reply(500, {"message": "Internal server error"})
