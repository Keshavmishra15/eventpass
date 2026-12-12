(function () {
  const enc = new TextEncoder();
  function b64url(bytes) {
    let s = btoa(String.fromCharCode.apply(null, Array.from(bytes)));
    return s.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }
  function decodeJwt(token) {
    try { return JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))); }
    catch (_) { return {}; }
  }
  async function sha256(text) { return crypto.subtle.digest("SHA-256", enc.encode(text)); }
  function randomVerifier() {
    const bytes = crypto.getRandomValues(new Uint8Array(48));
    return b64url(bytes);
  }
  const isLocal = () => APP_CONFIG.MODE === "local";
  async function login() {
    if (isLocal()) { location.assign("login.html"); return; }
    if (!APP_CONFIG.COGNITO_DOMAIN || !APP_CONFIG.COGNITO_CLIENT_ID) {
      throw new Error("Set Cognito domain and client ID in web/config.js after deploying the AWS stack.");
    }
    const verifier = randomVerifier();
    sessionStorage.setItem("pkce_verifier", verifier);
    const challenge = b64url(new Uint8Array(await sha256(verifier)));
    const url = new URL(APP_CONFIG.COGNITO_DOMAIN.replace(/\/$/, "") + "/oauth2/authorize");
    url.search = new URLSearchParams({
      response_type: "code", client_id: APP_CONFIG.COGNITO_CLIENT_ID,
      redirect_uri: APP_CONFIG.REDIRECT_URI, scope: "openid email profile",
      code_challenge_method: "S256", code_challenge: challenge
    }).toString();
    location.assign(url.toString());
  }
  async function finishLogin() {
    const params = new URLSearchParams(location.search);
    const code = params.get("code");
    if (params.get("error")) throw new Error(params.get("error_description") || params.get("error"));
    if (!code) throw new Error("No authorisation code was returned.");
    const verifier = sessionStorage.getItem("pkce_verifier");
    if (!verifier) throw new Error("Login session expired. Please try again.");
    const tokenUrl = APP_CONFIG.COGNITO_DOMAIN.replace(/\/$/, "") + "/oauth2/token";
    const response = await fetch(tokenUrl, { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ grant_type: "authorization_code", client_id: APP_CONFIG.COGNITO_CLIENT_ID,
        code, redirect_uri: APP_CONFIG.REDIRECT_URI, code_verifier: verifier }) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error_description || data.error || "Unable to complete login");
    sessionStorage.removeItem("pkce_verifier");
    sessionStorage.setItem("access_token", data.access_token);
    sessionStorage.setItem("id_token", data.id_token);
    sessionStorage.setItem("token_expiry", String(Date.now() + (data.expires_in || 3600) * 1000));
    return currentUser();
  }
  // ---- local mode only (no Cognito): pick / create a demo user ----
  function storeTokens(data) {
    sessionStorage.setItem("access_token", data.access_token);
    sessionStorage.setItem("id_token", data.id_token);
    sessionStorage.setItem("token_expiry", String(Date.now() + (data.expires_in || 3600) * 1000));
  }
  async function localCall(path, body, method) {
    const headers = { "Content-Type": "application/json" };
    const t = sessionStorage.getItem("id_token");
    if (t) headers.Authorization = "Bearer " + t;
    const res = await fetch(api(path), { method: method || (body ? "POST" : "GET"), headers, body: body ? JSON.stringify(body) : undefined });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || "Request failed (" + res.status + ")");
    return data;
  }
  async function localLogin(email, password) { sessionStorage.removeItem("id_token"); storeTokens(await localCall("/local/login", { email, password })); return currentUser(); }
  async function localSignup(name, email, password) { sessionStorage.removeItem("id_token"); storeTokens(await localCall("/local/signup", { name, email, password })); return currentUser(); }
  async function localUsers() { return (await localCall("/local/users")).users; }
  async function localCreateUser(u) { return (await localCall("/local/users", u)).user; }

  function currentUser() {
    const id = sessionStorage.getItem("id_token");
    if (!id) return null;
    const user = decodeJwt(id);
    if (user.exp && user.exp * 1000 < Date.now()) { logout(false); return null; }
    let groups = user["cognito:groups"] || [];
    if (typeof groups === "string") { try { groups = JSON.parse(groups); } catch (_) { groups = [groups]; } }
    return { sub: user.sub, name: user.name || user.email || "User", email: user.email || "", groups,
      role: ["Organiser", "Volunteer", "Attendee"].find(r => groups.includes(r)) || "Unassigned" };
  }
  async function request(path, options) {
    const token = sessionStorage.getItem("id_token");
    if (!token) throw new Error("Please sign in first.");
    const opts = options || {};
    opts.headers = Object.assign({ "Authorization": "Bearer " + token, "Content-Type": "application/json" }, opts.headers || {});
    const res = await fetch(api(path), opts);
    let data = {};
    try { data = await res.json(); } catch (_) {}
    if (!res.ok) throw new Error(data.message || "Request failed (" + res.status + ")");
    return data;
  }
  function logout(redirect) {
    sessionStorage.removeItem("access_token"); sessionStorage.removeItem("id_token"); sessionStorage.removeItem("token_expiry");
    if (redirect !== false && !isLocal() && APP_CONFIG.COGNITO_DOMAIN && APP_CONFIG.COGNITO_CLIENT_ID) {
      const url = APP_CONFIG.COGNITO_DOMAIN.replace(/\/$/, "") + "/logout?" + new URLSearchParams({
        client_id: APP_CONFIG.COGNITO_CLIENT_ID, logout_uri: APP_CONFIG.LOGOUT_URI });
      location.assign(url);
    } else if (redirect !== false) location.assign("index.html");
  }
  function requireRole(roles) {
    const user = currentUser();
    if (!user) { location.replace("login.html"); return null; }
    if (user.role === "Unassigned") { location.replace("login.html?error=role"); return null; }
    if (roles && !roles.includes(user.role)) { location.replace(user.role.toLowerCase() + "-dashboard.html"); return null; }
    return user;
  }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
  function toast(message, type) {
    let el = document.getElementById("toast");
    if (!el) { el = document.createElement("div"); el.id = "toast"; el.className = "toast"; document.body.appendChild(el); }
    el.textContent = message; el.dataset.type = type || "info"; el.classList.add("show");
    setTimeout(() => el.classList.remove("show"), 3500);
  }
  // ---- role-based navigation: every page gets the right menu for the signed-in role ----
  const NAV = {
    Organiser: [["organiser-dashboard.html", "Overview"], ["events.html", "Events"], ["attendees.html", "Attendees"],
                ["attendance.html", "Attendance"], ["scan.html", "Scanner"], ["users.html", "Users", "local"]],
    Volunteer: [["volunteer-dashboard.html", "Assigned events"], ["scan.html", "QR scanner"], ["attendance.html", "Attendance"]],
    Attendee: [["attendee-dashboard.html", "My pass"], ["attendee-dashboard.html#events", "My events"], ["attendee-dashboard.html#history", "Attendance history"]]
  };
  function renderNav() {
    const side = document.querySelector(".sidebar");
    const user = currentUser();
    if (!side || !user || !NAV[user.role]) return;
    const here = location.pathname.split("/").pop() || "index.html";
    const items = NAV[user.role].filter(i => i[2] !== "local" || isLocal());
    const home = NAV[user.role][0][0];
    side.innerHTML = '<a class="brand" href="' + home + '">\u2726 EventPass</a><span class="role-tag">' + user.role.toUpperCase() + '</span><nav>' +
      items.map(i => '<a href="' + i[0] + '"' + (i[0].split("#")[0] === here && (!i[0].includes("#") ? !location.hash : i[0].split("#")[1] === location.hash.slice(1)) ? ' class="active"' : "") + ">" + i[1] + "</a>").join("") +
      '</nav><div class="nav-user"><b>' + esc(user.name) + '</b><small>' + esc(user.email) + '</small></div><button class="nav-logout" id="navLogout">Sign out</button>';
    document.getElementById("navLogout").onclick = () => logout();
  }
  // ---- show/hide button on every password field ----
  const EYE = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  const EYE_OFF = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.9 10.9 0 0 1 12 19c-7 0-11-7-11-7a19.8 19.8 0 0 1 5.06-5.94M9.9 4.24A10.9 10.9 0 0 1 12 4c7 0 11 7 11 7a19.9 19.9 0 0 1-3.17 4.19M14.12 14.12A3 3 0 1 1 9.88 9.88"/><path d="M1 1l22 22"/></svg>';
  function addPasswordToggles() {
    document.querySelectorAll('input[type="password"]').forEach(function (input) {
      if (input.dataset.eye) return;
      input.dataset.eye = "1";
      const wrap = document.createElement("span"); wrap.className = "pw-wrap";
      input.parentNode.insertBefore(wrap, input); wrap.appendChild(input);
      const btn = document.createElement("button");
      btn.type = "button"; btn.className = "pw-eye"; btn.setAttribute("aria-label", "Show password"); btn.innerHTML = EYE;
      btn.onclick = function () {
        const show = input.type === "password";
        input.type = show ? "text" : "password";
        btn.innerHTML = show ? EYE_OFF : EYE;
        btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
      };
      wrap.appendChild(btn);
    });
  }
  document.addEventListener("DOMContentLoaded", addPasswordToggles);

  window.addEventListener("hashchange", renderNav);
  document.addEventListener("DOMContentLoaded", renderNav);

    function fmtTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    return isNaN(d) ? "—" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }
  window.Auth = { fmtTime, isLocal, localUsers, localLogin, localSignup, localCreateUser, renderNav, login, finishLogin, currentUser, request, logout, requireRole, esc, toast, decodeJwt };
})();
