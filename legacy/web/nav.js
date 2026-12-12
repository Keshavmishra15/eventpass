// One place for the icons + the bottom navigation dock.
// Every page loads this file, so icons stay the same everywhere.
(function () {
  window.ICONS = {
    home: '<svg viewBox="0 0 24 24"><path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/></svg>',
    scan: '<svg viewBox="0 0 24 24"><path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3"/><path d="M4 12h16"/></svg>',
    dash: '<svg viewBox="0 0 24 24"><rect x="4" y="12" width="4" height="8" rx="1"/><rect x="10" y="4" width="4" height="16" rx="1"/><rect x="16" y="9" width="4" height="11" rx="1"/></svg>',
    list: '<svg viewBox="0 0 24 24"><path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1.2"/><circle cx="4.5" cy="12" r="1.2"/><circle cx="4.5" cy="18" r="1.2"/></svg>'
  };

  // safe text for putting names into HTML
  window.esc = function (s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };

  var pages = [
    ["index.html", "Home", "home"],
    ["scan.html", "Scanner", "scan"],
    ["dashboard.html", "Dashboard", "dash"],
    ["attendance.html", "Attendance", "list"]
  ];
  var here = location.pathname.split("/").pop() || "index.html";

  var nav = document.createElement("nav");
  nav.className = "dock glass";
  nav.innerHTML = pages.map(function (p) {
    return '<a href="' + p[0] + '" class="' + (here === p[0] ? "active" : "") + '">' +
           window.ICONS[p[2]] + "<span>" + p[1] + "</span></a>";
  }).join("");
  document.body.appendChild(nav);

  // fill any <span data-icon="scan"></span> placeholders on the page
  document.querySelectorAll("[data-icon]").forEach(function (el) {
    el.innerHTML = window.ICONS[el.getAttribute("data-icon")] || "";
  });
})();
