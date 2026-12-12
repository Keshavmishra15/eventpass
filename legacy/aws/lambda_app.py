import json
import os
import time
import uuid

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError

db = boto3.resource("dynamodb")
attendees = db.Table(os.environ["ATTENDEES_TABLE"])
claims = db.Table(os.environ["CLAIMS_TABLE"])
scanlog = db.Table(os.environ["SCANLOG_TABLE"])

BENEFITS = ["entry", "lunch", "kit"]


def reply(code, body):
    return {"statusCode": code,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body)}


def count(table, **kwargs):
    total = 0
    resp = table.scan(Select="COUNT", **kwargs)
    total += resp["Count"]
    while "LastEvaluatedKey" in resp:
        resp = table.scan(Select="COUNT",
                          ExclusiveStartKey=resp["LastEvaluatedKey"], **kwargs)
        total += resp["Count"]
    return total


def claim(body):
    aid = str(body.get("attendee_id", "")).strip()
    benefit = body.get("benefit", "")

    if not aid or benefit not in BENEFITS:
        result, msg = "amber", "Missing ID or unknown benefit"
    else:
        who = attendees.get_item(Key={"attendee_id": aid}).get("Item")
        if not who:
            result, msg = "amber", "Not registered - check ID manually"
        else:
            try:
                # THE ATOMIC STEP: save only if this (attendee, benefit) row
                # does not exist yet. DynamoDB checks and saves in one step.
                claims.put_item(
                    Item={"attendee_id": aid, "benefit": benefit,
                          "claimed_at": int(time.time())},
                    ConditionExpression="attribute_not_exists(attendee_id)")
                result, msg = "green", f"{who['name']}: {benefit} OK"
            except ClientError as e:
                if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    result, msg = "red", f"{who['name']}: {benefit} ALREADY CLAIMED"
                else:
                    raise

    scanlog.put_item(Item={"scan_id": str(uuid.uuid4()), "attendee_id": aid,
                           "benefit": benefit, "result": result,
                           "at": int(time.time())})
    return reply(200, {"result": result, "message": msg})


def add_attendee(body):
    aid = str(body.get("attendee_id", "")).strip()
    if not aid:
        return reply(400, {"message": "attendee_id required"})
    attendees.put_item(Item={"attendee_id": aid,
                             "name": body.get("name", ""),
                             "college": body.get("college", "")})
    return reply(200, {"ok": True})


def stats():
    claimed = {b: count(claims, FilterExpression=Attr("benefit").eq(b))
               for b in BENEFITS}
    return reply(200, {
        "registered": count(attendees),
        "claimed": claimed,
        "blocked_attempts": count(scanlog, FilterExpression=Attr("result").eq("red")),
    })


def handler(event, context):
    route = event["routeKey"]          # e.g. "POST /claim"
    body = json.loads(event["body"]) if event.get("body") else {}

    if route == "POST /claim":
        return claim(body)
    if route == "POST /attendees":
        return add_attendee(body)
    if route == "GET /stats":
        return stats()
    return reply(404, {"message": "not found"})