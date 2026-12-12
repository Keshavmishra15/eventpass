# Architecture and upgrade plan

## Existing project reviewed

The supplied archive contains a FastAPI + SQLite local demo (`main.py`), a Lambda implementation (`lambda/app.py`), a SAM template (`template.yaml`) and four HTML pages (`index.html`, `scan.html`, `dashboard.html`, `attendance.html`). The AWS template originally created three DynamoDB tables: attendees, claims and scan log. The local demo uses SQLite tables for attendees, attendance and scan log. The original entry/benefit claim path already used a conditional insert/update to prevent repeated claims. The original QR scanner library and S3/CloudFront hosting assets are retained.

## Changes in this upgrade

1. Keep the original local prototype unchanged for fallback/demo purposes.
2. Replace the AWS Lambda data layer with one DynamoDB single-table model.
3. Add Cognito user pool, Hosted UI client, role groups and API Gateway JWT authorizer.
4. Add backend role enforcement, signed QR issuance/verification and transactional check-in/claims (entry per session; lunch/kit once per event) and unique event-level attendance markers for daily progress.
5. Add event/session registration, capacity checks and volunteer assignment.
6. Add separate organiser, volunteer and attendee interfaces in the existing HTML/CSS/Vanilla JS stack.
7. Add a daily attendee progress view and organiser statistics.
8. Add deployment instructions; no AWS resources are created until the user deploys the SAM template.

## Security boundaries

Frontend route redirects are only a user experience feature. Authorisation is enforced in Lambda from API Gateway-verified JWT claims. DynamoDB stores user profile data and event operations; Cognito remains the identity provider. The Lambda execution role is scoped to the one application table. QR HMAC signing secrets are never sent to the browser.

## Known implementation limits to test before production

- Cognito users must be added to the correct group by an administrator after sign-up; group self-selection is not permitted.
- The attendee registration form accepts the Cognito `sub`; a production organiser console should offer a Cognito user search/invite workflow instead of asking staff to copy a subject manually.
- The current attendee dashboard uses a QR rendering CDN; host a pinned QR library locally if the event venue may have restricted internet access.
- Dashboard list queries have prototype-sized result limits; implement full pagination/aggregate counters for large deployments.
- The local FastAPI/SQLite mode still represents the original prototype and does not emulate Cognito roles or the new AWS single-table APIs.
