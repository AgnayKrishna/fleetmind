// Where the dashboard finds the FleetMind backend.
// Empty string = same server that serves this page (local run).
// On GitHub Pages this points at the Render backend; anywhere else (local run,
// share.bat) it stays empty so the page talks to the server that served it.
// On your own PC, ?api=http://localhost:8000 in the page URL overrides it.
window.FLEET_API_URL = location.hostname.endsWith("github.io")
  ? "https://fleetmind-brr9.onrender.com"
  : "";
