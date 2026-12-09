import { useEffect, useState } from "react";
import { AlertTriangle, Loader2, RefreshCcw } from "@/components/Icons";
import { api } from "@/lib/api";
import { toast } from "sonner";

// Registration-to-attendance funnel for one webinar, plus the import that brings in RSVPs and
// attendance from any platform (Circle, Zoom, Teams... or any CSV export).
// "Not tracked" means we have no data for that stage, never zero.

const card = { border: "1px solid var(--border)", background: "var(--bg-surface)", boxShadow: "var(--shadow-sm)" };
const PLATFORMS = [["circle", "Circle"], ["zoom", "Zoom"], ["teams", "Microsoft Teams"], ["livestorm", "Livestorm"],
  ["gotowebinar", "GoToWebinar"], ["webex", "Webex"], ["luma", "Luma"], ["eventbrite", "Eventbrite"],
  ["google_meet", "Google Meet"], ["csv", "Other / CSV"]];

// Simple CSV reader: handles quotes and commas or semicolons/tabs.
function parseCsv(text) {
  const first = (text.split(/\r?\n/)[0] || "");
  const sep = first.includes("\t") ? "\t" : (first.split(";").length > first.split(",").length ? ";" : ",");
  const rows = []; let row = []; let cell = ""; let q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') q = false; else cell += c;
    } else if (c === '"') q = true;
    else if (c === sep) { row.push(cell); cell = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(cell); cell = ""; if (row.some(x => x.trim())) rows.push(row); row = [];
    } else cell += c;
  }
  row.push(cell); if (row.some(x => x.trim())) rows.push(row);
  return rows;
}

const FIELD_MATCH = {
  email: /e-?mail/i, name: /^(full )?name$|^attendee|first name|user name/i, phone: /phone|mobile/i,
  registered_at: /regist(ration|ered).*(time|date)|rsvp.*(time|date)|created/i,
  attended: /^attended$|attendance|status|joined\?/i, duration_minutes: /duration|time in session|minutes/i,
  joined_at: /join time|joined at|first join/i, left_at: /leave time|left at|last leave/i,
};

function toRows(text) {
  const all = parseCsv(text.trim());
  if (!all.length) return [];
  const head = all[0].map(h => h.trim());
  const hasHeader = head.some(h => FIELD_MATCH.email.test(h));
  if (!hasHeader) {   // a plain list of emails, one per line or comma separated
    return text.split(/[\s,;]+/).map(e => e.trim()).filter(e => e.includes("@")).map(email => ({ email }));
  }
  const idx = {};
  Object.entries(FIELD_MATCH).forEach(([k, re]) => { const i = head.findIndex(h => re.test(h)); if (i >= 0) idx[k] = i; });
  return all.slice(1).map(r => {
    const o = {};
    Object.entries(idx).forEach(([k, i]) => { if ((r[i] || "").trim()) o[k] = r[i].trim(); });
    return o;
  }).filter(o => (o.email || "").includes("@"));
}

function Stage({ s }) {
  const tracked = s.count !== null && s.count !== undefined;
  return (
    <div className="flex items-baseline justify-between gap-3 py-2 border-b last:border-b-0" style={{ borderColor: "var(--border)" }}
      data-testid={`funnel-${s.key}`}>
      <div>
        <div className="text-sm font-medium">{s.label}</div>
        {s.note && <div className="text-xs" style={{ color: "var(--text-tertiary)" }}>{s.note}</div>}
      </div>
      <div className="text-right whitespace-nowrap">
        {tracked
          ? <span className="text-sm font-semibold">{s.count}</span>
          : <span className="text-xs" style={{ color: "var(--text-tertiary)" }}>Not tracked</span>}
        {tracked && s.rate !== null && s.rate !== undefined &&
          <span className="text-xs ml-2" style={{ color: "var(--text-tertiary)" }}>{s.rate}% of {s.of}</span>}
      </div>
    </div>
  );
}

export function AttendanceFunnel({ webinar }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [kind, setKind] = useState("attendance");
  const [platform, setPlatform] = useState("csv");
  const [fullList, setFullList] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setLoading(true);
    try { setData((await api.get(`/webinars/${webinar.id}/funnel`)).data); }
    catch { setData(null); }
    finally { setLoading(false); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [webinar.id]);

  const onFile = async (e) => {
    const f = e.target.files?.[0];
    if (f) setText(await f.text());
    e.target.value = "";
  };

  const runImport = async () => {
    const rows = toRows(text);
    if (!rows.length) { toast.error("No email addresses found. Paste a CSV export or a list of emails."); return; }
    setBusy(true);
    try {
      const r = (await api.post(`/webinars/${webinar.id}/sync/${kind}`, { rows, platform, full_list: fullList })).data;
      if (kind === "registrants") {
        toast.success(`${r.added} new registrants added, ${r.already_registered} already there${r.invalid ? `, ${r.invalid} invalid` : ""}`);
      } else {
        toast.success(`${r.attended} attended, ${r.no_show} no-show recorded${r.not_registered?.length ? `. ${r.not_registered.length} emails aren't registrants` : ""}`);
      }
      setText("");
      load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Import failed");
    } finally { setBusy(false); }
  };

  if (loading && !data) return <div className="p-6 flex justify-center"><Loader2 className="animate-spin" size={18} /></div>;
  if (!data) return null;
  const a = data.attendance;

  return (
    <div className="mt-6 grid gap-4 lg:grid-cols-2" data-testid="attendance-funnel">
      <div className="rounded-xl p-5" style={card}>
        <div className="flex items-center justify-between mb-2">
          <h3 className="font-semibold">Registration to attendance</h3>
          <button onClick={load} data-testid="funnel-refresh" className="text-xs flex items-center gap-1" style={{ color: "var(--text-tertiary)" }}>
            <RefreshCcw size={12} /> Refresh
          </button>
        </div>
        <div className="grid grid-cols-3 gap-2 mb-3 text-center">
          {[["Attended", a.attended], ["No-show", a.no_show], ["Unknown", a.unknown]].map(([l, v]) => (
            <div key={l} className="rounded-lg py-2" style={{ background: "var(--bg-subtle, rgba(127,127,127,.08))" }}>
              <div className="text-lg font-semibold">{v}</div>
              <div className="text-xs" style={{ color: "var(--text-tertiary)" }}>{l}</div>
            </div>
          ))}
        </div>
        <div className="text-xs mb-3" style={{ color: "var(--text-tertiary)" }} data-testid="funnel-rate">
          {a.rate !== null
            ? <>Attendance: {a.attended} of {a.registered} registered ({a.rate}%). Of those with known attendance: {a.rate_of_known}%.{a.source && ` Source: ${a.source}.`}</>
            : "Attendance rate shows once attendance is imported."}
        </div>
        {data.stages.map(s => <Stage key={s.key} s={s} />)}
        {data.warnings.map(w => (
          <div key={w} className="mt-3 text-xs flex gap-2" style={{ color: "#B45309" }}><AlertTriangle size={14} /> {w}</div>
        ))}
        {data.brevo_webhook_url && (
          <details className="mt-3 text-xs" data-testid="brevo-webhook">
            <summary className="cursor-pointer font-medium">Track delivery and clicks (Brevo)</summary>
            <p className="mt-2" style={{ color: "var(--text-tertiary)" }}>
              In Brevo go to Transactional, Settings, Webhooks, Add a new webhook. Paste this URL and tick
              Delivered, Clicked, Hard bounce, Soft bounce, Blocked, Spam and Unsubscribed.
            </p>
            <div className="mt-2 flex gap-2">
              <input readOnly value={data.brevo_webhook_url} className="flex-1 border rounded px-2 py-1 text-xs bg-transparent" />
              <button data-testid="copy-brevo-webhook" className="border rounded px-2"
                onClick={() => { navigator.clipboard.writeText(data.brevo_webhook_url); toast.success("Copied"); }}>Copy</button>
            </div>
          </details>
        )}
      </div>

      <div className="rounded-xl p-5" style={card}>
        <h3 className="font-semibold mb-1">Import RSVPs or attendance</h3>
        <p className="text-xs mb-3" style={{ color: "var(--text-tertiary)" }}>
          Export the list from your webinar platform and drop it here. Registrations made on another
          platform then get reminders, and invitees who already registered stop getting invites.
        </p>
        <div className="flex flex-wrap gap-2 mb-2">
          <select data-testid="import-kind" value={kind} onChange={e => setKind(e.target.value)} className="border rounded px-2 py-1 text-sm bg-transparent">
            <option value="attendance">Attendance report</option>
            <option value="registrants">RSVPs / registrations</option>
          </select>
          <select data-testid="import-platform" value={platform} onChange={e => setPlatform(e.target.value)} className="border rounded px-2 py-1 text-sm bg-transparent">
            {PLATFORMS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <label className="border rounded px-2 py-1 text-sm cursor-pointer">
            Choose CSV<input data-testid="import-file" type="file" accept=".csv,.txt,text/csv" className="hidden" onChange={onFile} />
          </label>
        </div>
        <textarea data-testid="import-text" value={text} onChange={e => setText(e.target.value)} rows={6}
          placeholder={"Paste a CSV export, or emails one per line"}
          className="w-full border rounded p-2 text-xs font-mono bg-transparent" />
        {kind === "attendance" && (
          <label className="flex items-start gap-2 text-xs mt-2">
            <input data-testid="import-full-list" type="checkbox" checked={fullList} onChange={e => setFullList(e.target.checked)} className="mt-0.5" />
            <span>This is the full list of people who joined. Mark every other registrant as a no-show.
              Leave it off and the others stay "unknown".</span>
          </label>
        )}
        <div className="flex items-center justify-between mt-3">
          <span className="text-xs" style={{ color: "var(--text-tertiary)" }}>{text.trim() ? `${toRows(text).length} rows found` : ""}</span>
          <button data-testid="import-run" disabled={busy || !text.trim()} onClick={runImport}
            className="px-3 py-1.5 rounded-md text-sm font-medium disabled:opacity-50" style={{ background: "var(--text-primary)", color: "var(--bg-surface)" }}>
            {busy ? "Importing…" : "Import"}
          </button>
        </div>
      </div>
    </div>
  );
}
