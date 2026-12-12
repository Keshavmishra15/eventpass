# EventPass – AWS Archathon 2026

See [`README_AWS.md`](README_AWS.md) for the AWS deployment guide, Cognito setup, API routes and single-table DynamoDB model. See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the review of the supplied project and the upgrade decisions.

- `web/` – new HTML/CSS/Vanilla JS role-based AWS frontend.
- `lambda/app.py` – AWS Lambda API using one DynamoDB table.
- `template.yaml` – SAM infrastructure template.
- **`run-local.bat` – run the full app locally (no AWS). See [`README_LOCAL.md`](README_LOCAL.md).**
- `localdev/` – local server: runs `lambda/app.py` on an in-memory DynamoDB with a local sign-in.
- `legacy/` – preserved original local SQLite/FastAPI UI and original three-table AWS implementation.
- `run.bat` – run the preserved original SQLite prototype (old UI).
- `run-aws-frontend.bat` – serve the new frontend locally after configuring `web/config.js` to use your deployed AWS API/Cognito outputs.

The AWS resources have not been deployed from this environment. Configure the stack and verify it in your AWS account before using it at the event.
