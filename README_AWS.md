# EventPass – AWS Archathon upgrade

This folder keeps the original local prototype and adds an AWS serverless implementation for the role-based event application.

## What is preserved

- `main.py`: original FastAPI + SQLite local prototype. Kept intact for the original local demo.
- `web/html5-qrcode.min.js`: existing QR scanner library.
- `web/style.css`: original glass-theme styles, extended with responsive role-based layouts.
- Existing `data/`, `qr_codes/`, `tools/` and batch files are retained.
- `legacy/` contains a preserved copy of the original local web pages, original local FastAPI entry point and original AWS three-table files for reference.
- `run.bat` launches the preserved local SQLite prototype from `legacy/`; `run-aws-frontend.bat` serves the new AWS-connected frontend on port 5500.

The local FastAPI prototype still uses its original SQLite tables and old `/claim`, `/attendees`, `/attendance`, `/stats` endpoints. The AWS deployment uses the new single-table DynamoDB API in `lambda/app.py`. These are two different execution modes; the local prototype is not the production AWS backend. The original web pages are preserved under `legacy/web/` so they remain available for comparison.

## AWS implementation added

- Three Cognito groups: `Organiser`, `Volunteer`, `Attendee`.
- Cognito Hosted UI login with OAuth Authorization Code + PKCE.
- API Gateway HTTP API JWT authorizer.
- One DynamoDB table: `EventManagementDB`.
- Lambda endpoints for profile, events, sessions, attendee registrations, volunteer assignments, QR generation, scan/claim, attendance history, daily progress and organiser statistics.
- HMAC-signed attendee QR payloads. The HMAC secret is only a Lambda environment parameter and is not shipped to the browser.
- Atomic DynamoDB transactions for entry + entry claim and for lunch/kit claims.
- Event capacity is reserved transactionally with registration to prevent oversubscription.
- S3 private bucket + CloudFront Origin Access Control for frontend hosting.
- CloudWatch Lambda logs.

## DynamoDB single-table key model

| Record | PK | SK | Important index keys |
|---|---|---|---|
| User profile | `USER#<cognito-sub>` | `PROFILE` | GSI4: `USERS` / `<role>#<name>#<sub>` |
| Event | `EVENT#<eventId>` | `META` | GSI1: `EVENTS` / `<date>#<eventId>` |
| Session | `EVENT#<eventId>` | `SESSION#<sessionId>` | Base-table event query |
| Registration | `EVENT#<eventId>` | `REG#<attendeeId>#<sessionId>` | GSI2: `USER#<sub>` / `REG#<date>#...` |
| Session attendance | `EVENT#<eventId>` | `ATT#<attendeeId>#<sessionId>` | GSI2: `USER#<sub>` / `ATT#<date>#...`; GSI3: `DAY#<date>` / `EVENT#...` |
| Event attendance marker | `EVENT#<eventId>` | `ATT_EVENT#<attendeeId>` | One unique daily-progress record per attendee/event |
| Claim | `EVENT#<eventId>` | `CLAIM#<attendeeId>#<scope>#<benefit>` | Entry is session-scoped; lunch and kit are event-scoped |
| Volunteer assignment | `EVENT#<eventId>` | `VOLUNTEER#<sub>` | GSI1: `VOLUNTEER#<sub>` / `EVENT#<eventId>` |
| Audit log | `EVENT#<eventId>` | `LOG#<timestamp>#<uuid>` | Base-table event query |

All organiser, volunteer and attendee application profiles are records in this one table. Cognito stores authentication identities and credentials separately; it is not a second application database.

## API routes

| Method | Path | Access |
|---|---|---|
| GET | `/health` | Public health check |
| GET/PATCH | `/me` | Any signed-in role; provisions/updates own profile |
| GET | `/qr` | Attendee |
| GET/POST | `/events` | Signed-in / Organiser |
| GET/PATCH/DELETE | `/events/{eventId}` | Signed-in / Organiser for edits/cancel |
| POST | `/events/{eventId}/sessions` | Organiser |
| POST | `/events/{eventId}/registrations` | Organiser |
| GET | `/events/{eventId}/registrations` | Organiser or assigned Volunteer |
| POST | `/events/{eventId}/volunteers` | Organiser |
| GET | `/events/{eventId}/attendance` | Organiser or assigned Volunteer |
| POST | `/scan` | Organiser or Volunteer |
| GET | `/stats` | Organiser |
| GET | `/me/attendance` | Attendee |
| GET | `/me/progress?date=YYYY-MM-DD` | Attendee |
| GET | `/attendees?q=...` | Organiser |

## Deployment

**Important migration precaution:** the original AWS template created three separate DynamoDB tables. This upgraded template creates a new table named `EventManagementDB`; it does not migrate records from the old tables automatically. If the old template has already been deployed, back up/export its tables and deploy this as a new SAM stack name (for example `eventpass-single-table`) first. Keep the old stack until the new deployment and data checks succeed. Do not update/delete the old stack before preserving its data.

Prerequisites: AWS CLI configured, AWS SAM CLI installed, and permission to create Cognito, API Gateway, Lambda, DynamoDB, S3 and CloudFront resources.

1. Choose an AWS region (the PPT recommends a budget-first deployment; `ap-south-1` is a sensible default if suitable for your account).
2. Generate a strong QR signing secret locally:

   ```bash
   openssl rand -hex 32
   ```

3. Build and deploy:

   ```bash
   sam build
   sam deploy --guided
   ```

   Provide a globally unique lowercase `CognitoDomainPrefix` and a random `QRHmacSecret` of at least 32 characters. Do not commit the secret to Git or place it in `web/config.js`. The CloudFormation parameter is marked `NoEcho`; for a production deployment, consider moving the signing key to Secrets Manager and granting Lambda read-only access to that secret.

4. After deployment, copy these CloudFormation outputs:
   - `ApiUrl`
   - `CognitoHostedUi`
   - `UserPoolClientId`
   - `WebBucketName`
   - `WebUrl`

5. Edit `web/config.js`:

   ```js
   const APP_CONFIG = {
     API_BASE: "<ApiUrl>",
     COGNITO_DOMAIN: "<CognitoHostedUi>",
     COGNITO_CLIENT_ID: "<UserPoolClientId>",
     REDIRECT_URI: window.location.origin + "/callback.html",
     LOGOUT_URI: window.location.origin + "/index.html"
   };
   ```

6. Upload the frontend:

   ```bash
   aws s3 sync web/ s3://<WebBucketName>/ --delete
   ```

7. Invalidate CloudFront after updates:

   ```bash
   aws cloudfront create-invalidation --distribution-id <distribution-id> --paths "/*"
   ```

8. Open the `WebUrl`, create accounts through Cognito Hosted UI, then assign each user to the appropriate Cognito group in the Cognito console. Users without a group are not granted organiser/volunteer/attendee API permissions.

9. Test with one account per role. Create an event and a session, register an attendee using that attendee's Cognito `sub`, assign a volunteer, then scan the attendee QR at entry, lunch and kit counters.

## Frontend configuration

The role-based frontend pages are:

- `login.html` – Cognito Hosted UI sign-in.
- `organiser-dashboard.html` – organiser metrics and event overview.
- `events.html` – event creation, sessions, attendee registration and volunteer assignment.
- `volunteer-dashboard.html` – assigned events.
- `scan.html` – signed QR scanner and manual ID fallback.
- `attendee-dashboard.html` – personal QR, event list, daily progress and attendance history.
- `attendance.html` – event attendance sheet and CSV export.

The attendee QR is generated from the signed payload returned by Lambda. The QR contains an opaque attendee reference and HMAC signature, not name/email/college data.

## Security and operational notes

- API Gateway verifies Cognito JWTs; Lambda also checks the verified `cognito:groups` claim for every protected route.
- Organisers can manage events. Volunteers can only see and scan events assigned to their Cognito `sub`. Attendees can only query their own records.
- Entry attendance and the entry claim are written in one DynamoDB transaction. A separate event-level attendance marker keeps daily progress unique per event even when the attendee checks into multiple sessions. Lunch and kit claims require an event-level attendance marker and use event-scoped conditional claim records, so they can each be collected only once per event.
- Manual ID entry is retained as the PPT's camera-failure fallback. Volunteers should check an identity document for high-value benefits because manually typed IDs do not carry a QR signature.
- A signed QR proves that the payload was issued by the system; it does not prove that the person holding a copied screenshot is the registered attendee.
- This build has not been deployed to your AWS account from this environment. Replace configuration placeholders and deploy/test in your account before presenting it as a live AWS deployment.
- Review the single-table indexes and request volume with actual event sizes before production. Dashboard queries currently use bounded query limits suitable for an Archathon prototype; production reporting should paginate all results or use maintained aggregates.

## Local checks

From the project folder, run:

```bash
python -m unittest discover -s tests -v
python -m py_compile lambda/app.py
```

The included automated tests cover QR signature generation/tamper rejection, JWT group-claim parsing, request parsing, the health route, YAML structure, the single-table requirement and Cognito group resources. They do not replace an AWS integration test against a deployed DynamoDB table/API Gateway authorizer.
