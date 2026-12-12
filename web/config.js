// ---------------------------------------------------------------------------
// MODE = "local"  -> runs on your laptop (run-local.bat). No AWS, no Cognito.
//                    Backend is localdev/server.py, API is served at /api.
// MODE = "aws"    -> uses Cognito + API Gateway + Lambda + DynamoDB.
//                    Fill API_BASE / COGNITO_* from the CloudFormation outputs
//                    after deploying template.yaml (see README_AWS.md).
// Never put AWS access keys or the QR HMAC secret here.
// ---------------------------------------------------------------------------
const APP_CONFIG = {
  MODE: "local", // "local" | "aws"
  API_BASE: "/api", // local: "/api"   aws: https://abc123.execute-api.ap-south-1.amazonaws.com (no trailing slash)
  COGNITO_DOMAIN: "", // aws only, e.g. https://your-prefix.auth.ap-south-1.amazoncognito.com
  COGNITO_CLIENT_ID: "", // aws only
  REDIRECT_URI: window.location.origin + "/callback.html",
  LOGOUT_URI: window.location.origin + "/index.html"
};
function api(path) { return APP_CONFIG.API_BASE + path; }
