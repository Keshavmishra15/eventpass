// Localhost: keep API_BASE empty ("").
// Later, when you deploy to AWS, put your API Gateway address here, e.g.
// const API_BASE = "https://abc123.execute-api.ap-south-1.amazonaws.com";
const API_BASE = "";

function api(path) {
  return API_BASE + path;
}
