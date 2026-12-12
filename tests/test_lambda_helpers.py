import importlib.util
import json
import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("EVENTS_TABLE", "EventManagementDB")
os.environ.setdefault("QR_HMAC_SECRET", "test-only-secret-with-more-than-32-characters")
spec = importlib.util.spec_from_file_location("eventpass_lambda", ROOT / "lambda" / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class HelperTests(unittest.TestCase):
    def test_signed_qr_round_trip(self):
        payload = app.make_qr_payload("attendee-sub-123")
        self.assertEqual(app.verify_qr(payload), "attendee-sub-123")

    def test_signed_qr_tampering_is_rejected(self):
        payload = app.make_qr_payload("attendee-sub-123")
        parts = payload.split(".")
        parts[1] = parts[1][:-1] + ("A" if parts[1][-1] != "A" else "B")
        self.assertIsNone(app.verify_qr(".".join(parts)))

    def test_malformed_qr_is_rejected(self):
        self.assertIsNone(app.verify_qr("A1"))
        self.assertIsNone(app.verify_qr("EV1.invalid.invalid"))

    def test_body_parser(self):
        self.assertEqual(app.body_of({"body": '{"benefit":"entry"}'}), {"benefit": "entry"})
        self.assertIsNone(app.body_of({"body": "not-json"}))

    def test_verified_cognito_group_claims_are_parsed(self):
        ctx = app.user_context({"requestContext": {"authorizer": {"jwt": {"claims": {
            "sub": "user-1", "email": "a@example.com", "cognito:groups": '["Volunteer"]'
        }}}}})
        self.assertEqual(ctx["sub"], "user-1")
        self.assertIn("Volunteer", ctx["roles"])

    def test_health_route(self):
        result = app.handler({"rawPath": "/health", "requestContext": {"http": {"method": "GET"}}}, None)
        self.assertEqual(result["statusCode"], 200)
        self.assertTrue(json.loads(result["body"])["ok"])

    def test_protected_stats_requires_organiser_group(self):
        result = app.handler({"rawPath": "/stats", "requestContext": {"http": {"method": "GET"},
            "authorizer": {"jwt": {"claims": {"sub": "user-1", "cognito:groups": '["Attendee"]'}}}}}, None)
        self.assertEqual(result["statusCode"], 403)
        self.assertIn("permission", json.loads(result["body"])["message"])


if __name__ == "__main__":
    unittest.main()
