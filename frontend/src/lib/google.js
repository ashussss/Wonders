// Google Identity Services helpers: "Sign in with Google" and Drive export.
import { api } from "./api";

let gisPromise = null;
let clientIdPromise = null;

export function loadGis() {
  if (window.google?.accounts) return Promise.resolve(window.google);
  if (!gisPromise) {
    gisPromise = new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = "https://accounts.google.com/gsi/client";
      s.async = true;
      s.onload = () => resolve(window.google);
      s.onerror = () => { gisPromise = null; reject(new Error("Could not load Google sign-in")); };
      document.head.appendChild(s);
    });
  }
  return gisPromise;
}

export function getGoogleClientId() {
  if (!clientIdPromise) {
    clientIdPromise = api.get("/auth/google/config")
      .then(r => r.data.client_id || "")
      .catch(() => { clientIdPromise = null; return ""; });
  }
  return clientIdPromise;
}

// Ask for drive.file only: the app can see just the files it creates.
const DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file";

function getDriveToken(clientId, hint) {
  return new Promise((resolve, reject) => {
    const tc = window.google.accounts.oauth2.initTokenClient({
      client_id: clientId,
      scope: DRIVE_SCOPE,
      login_hint: hint || undefined,
      callback: (resp) => (resp && resp.access_token ? resolve(resp.access_token) : reject(new Error(resp?.error || "Google access was not granted"))),
      error_callback: (err) => reject(new Error(err?.message || "Google access was not granted")),
    });
    tc.requestAccessToken();
  });
}

// Upload CSV text to the user's Google Drive as a Google Sheet. Returns the Sheet URL.
export async function exportCsvToGoogleSheet(title, csv, hint) {
  const clientId = await getGoogleClientId();
  if (!clientId) throw new Error("Google export is not set up yet");
  await loadGis();
  const token = await getDriveToken(clientId, hint);
  const boundary = "showup" + Math.random().toString(36).slice(2);
  const meta = { name: title, mimeType: "application/vnd.google-apps.spreadsheet" };
  const body = `--${boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n${JSON.stringify(meta)}\r\n`
    + `--${boundary}\r\nContent-Type: text/csv; charset=UTF-8\r\n\r\n${csv}\r\n--${boundary}--`;
  const r = await fetch("https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,webViewLink", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": `multipart/related; boundary=${boundary}` },
    body,
  });
  if (!r.ok) throw new Error("Google Drive did not accept the file. Please try again.");
  const f = await r.json();
  return f.webViewLink || `https://docs.google.com/spreadsheets/d/${f.id}/edit`;
}
