// Free webinar tools that do a real job in the browser (no sign-up, nothing is sent anywhere):
// calendar invite generator, reminder email generator, time zone converter, WhatsApp/SMS reminder generator.
// Registered in src/lib/seoPages.js (TOOLS) and mapped to these widgets in pages/Compare.jsx (WIDGETS).
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

const inputCls = "w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-white";
const pad = (n) => String(n).padStart(2, "0");
const localInput = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
const defaultStart = () => { const d = new Date(Date.now() + 7 * 864e5); d.setHours(11, 0, 0, 0); return localInput(d); };
const icsDate = (d) => d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
const icsText = (s) => String(s).replace(/[\\,;]/g, (m) => "\\" + m).replace(/\r?\n/g, "\\n");

function Field({ label, children }) {
  return <label className="block text-sm text-gray-400">{label}<div className="mt-1">{children}</div></label>;
}

function CopyBtn({ text, label = "Copy" }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" className="bg-white/10 hover:bg-white/20 text-white text-sm px-3 py-1.5 rounded-lg"
      onClick={async () => { try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch (e) { /* clipboard blocked */ } }}>
      {done ? "Copied" : label}
    </button>
  );
}

function download(name, text, type) {
  try {
    const url = URL.createObjectURL(new Blob([text], { type }));
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e) { /* ignore */ }
}

function NextStep({ text }) {
  return (
    <p className="text-sm text-gray-400 mt-6 border-t border-white/10 pt-4">
      {text} <Link to="/register" className="text-orange-400 underline">ShowUpAI writes and sends the whole 11-touch sequence for you</Link>, and you approve every message. 14-day free trial.
    </p>
  );
}

// ── Calendar invite generator ────────────────────────────────────────────────
export function CalendarInviteGenerator() {
  const [title, setTitle] = useState("Live webinar: how to get more registrants to show up");
  const [start, setStart] = useState(defaultStart());
  const [mins, setMins] = useState(45);
  const [link, setLink] = useState("");
  const [desc, setDesc] = useState("Join live. Bring your questions.");
  const s = useMemo(() => new Date(start), [start]);
  const ok = !Number.isNaN(s.getTime()) && title.trim();
  const e = ok ? new Date(s.getTime() + Math.max(5, Number(mins) || 30) * 60000) : null;
  const body = [desc.trim(), link.trim() && `Join link: ${link.trim()}`].filter(Boolean).join("\n\n");
  const ics = ok ? ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ShowUpAI//Invite generator//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "BEGIN:VEVENT",
    `UID:${s.getTime()}-${Math.abs(title.length * 97)}@showupai.live`, `DTSTAMP:${icsDate(new Date())}`, `DTSTART:${icsDate(s)}`, `DTEND:${icsDate(e)}`,
    `SUMMARY:${icsText(title)}`, `DESCRIPTION:${icsText(body)}`, link.trim() ? `LOCATION:${icsText(link.trim())}` : null,
    "BEGIN:VALARM", "TRIGGER:-PT1H", "ACTION:DISPLAY", "DESCRIPTION:Webinar starts in 1 hour", "END:VALARM", "END:VEVENT", "END:VCALENDAR"].filter(Boolean).join("\r\n") : "";
  const g = ok ? `https://calendar.google.com/calendar/render?action=TEMPLATE&text=${encodeURIComponent(title)}&dates=${icsDate(s)}/${icsDate(e)}&details=${encodeURIComponent(body)}&location=${encodeURIComponent(link.trim())}` : "";
  const o = ok ? `https://outlook.live.com/calendar/0/deeplink/compose?path=/calendar/action/compose&rru=addevent&subject=${encodeURIComponent(title)}&startdt=${encodeURIComponent(s.toISOString())}&enddt=${encodeURIComponent(e.toISOString())}&body=${encodeURIComponent(body)}&location=${encodeURIComponent(link.trim())}` : "";
  return (
    <div>
      <div className="grid sm:grid-cols-2 gap-4 mb-4">
        <Field label="Webinar title"><input className={inputCls} value={title} onChange={(x) => setTitle(x.target.value)} /></Field>
        <Field label="Start (your local time)"><input className={inputCls} type="datetime-local" value={start} onChange={(x) => setStart(x.target.value)} /></Field>
        <Field label="Length (minutes)"><input className={inputCls} type="number" min="5" value={mins} onChange={(x) => setMins(x.target.value)} /></Field>
        <Field label="Join link"><input className={inputCls} placeholder="https://zoom.us/j/..." value={link} onChange={(x) => setLink(x.target.value)} /></Field>
      </div>
      <Field label="Description"><textarea className={inputCls} rows={3} value={desc} onChange={(x) => setDesc(x.target.value)} /></Field>
      {ok ? (
        <div className="flex flex-wrap gap-2 mt-4">
          <button type="button" onClick={() => download("webinar-invite.ics", ics, "text/calendar")} className="bg-orange-600 hover:bg-orange-500 text-white font-bold px-4 py-2 rounded-lg">Download .ics</button>
          <a href={g} target="_blank" rel="noreferrer" className="bg-white/10 hover:bg-white/20 text-white px-4 py-2 rounded-lg">Add to Google Calendar</a>
          <a href={o} target="_blank" rel="noreferrer" className="bg-white/10 hover:bg-white/20 text-white px-4 py-2 rounded-lg">Add to Outlook</a>
          <CopyBtn text={ics} label="Copy .ics text" />
        </div>
      ) : <p className="text-gray-500 text-sm mt-4">Enter a title and a start time.</p>}
      <p className="text-xs text-gray-500 mt-3">The invite includes a reminder one hour before. The time is saved as an exact moment, so each person sees it in their own time zone.</p>
      <NextStep text="Attach this invite to your registration confirmation." />
    </div>
  );
}

// ── Reminder email generator ─────────────────────────────────────────────────
const EMAIL_TOUCHES = {
  confirm: { label: "Registration confirmation", subject: "You're in: {title} on {when}", body: "Hi {first},\n\nYou're registered for {title}.\n\nWhen: {when}\nWhere: {link}\n\nAdd it to your calendar now so it doesn't get lost: the invite is attached.\n\nWhat we'll cover:\n- {point1}\n- {point2}\n\nSee you there,\n{host}" },
  week: { label: "1 week before", subject: "One idea from next week's {title}", body: "Hi {first},\n\n{title} is a week away ({when}).\n\nHere's one idea from the session so you can try it before we meet: {point1}.\n\nOn the day we'll go deeper on {point2}. Reply to this email with the question you want answered and I'll cover it live.\n\n{host}" },
  day: { label: "1 day before", subject: "Tomorrow: {title} ({when})", body: "Hi {first},\n\nTomorrow at {when} we go live with {title}.\n\nAgenda:\n1. {point1}\n2. {point2}\n3. Live Q&A\n\nYour link: {link}\n\nSave it somewhere you can find it tomorrow.\n\n{host}" },
  hour: { label: "1 hour before", subject: "Starting in 1 hour: {title}", body: "Hi {first},\n\nWe start in one hour.\n\nJoin here: {link}\n\nSee you inside,\n{host}" },
  noshow: { label: "After the event, for no-shows", subject: "You missed {title}. Here's the replay", body: "Hi {first},\n\nSorry we missed you at {title}. Here's the replay: {replay}\n\nIf you only have 5 minutes, start with {point1}.\n\nWant to apply it to your own situation? Reply to this email and I'll point you to the next step.\n\n{host}" },
};

export function ReminderEmailGenerator() {
  const [f, setF] = useState({ title: "Webinar title", when: "Thursday 11:00 AM ET", host: "Your name", link: "https://", replay: "https://", first: "there", point1: "the first thing you'll show", point2: "the second thing you'll show" });
  const [kind, setKind] = useState("day");
  const fill = (s) => s.replace(/\{(\w+)\}/g, (m, k) => (f[k] !== undefined && String(f[k]).trim() ? f[k] : m));
  const t = EMAIL_TOUCHES[kind];
  const subject = fill(t.subject), body = fill(t.body);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <div>
      <div className="flex flex-wrap gap-2 mb-4">{Object.entries(EMAIL_TOUCHES).map(([k, v]) => (
        <button key={k} type="button" onClick={() => setKind(k)} className={`text-sm px-3 py-1.5 rounded-lg border ${kind === k ? "border-orange-500 text-white bg-orange-600/20" : "border-white/10 text-gray-400"}`}>{v.label}</button>
      ))}</div>
      <div className="grid sm:grid-cols-2 gap-4 mb-4">
        <Field label="Webinar title"><input className={inputCls} value={f.title} onChange={set("title")} /></Field>
        <Field label="Date and time (with time zone)"><input className={inputCls} value={f.when} onChange={set("when")} /></Field>
        <Field label="Your name"><input className={inputCls} value={f.host} onChange={set("host")} /></Field>
        <Field label="Join link"><input className={inputCls} value={f.link} onChange={set("link")} /></Field>
        <Field label="Point 1 you'll cover"><input className={inputCls} value={f.point1} onChange={set("point1")} /></Field>
        <Field label="Point 2 you'll cover"><input className={inputCls} value={f.point2} onChange={set("point2")} /></Field>
        {kind === "noshow" && <Field label="Replay link"><input className={inputCls} value={f.replay} onChange={set("replay")} /></Field>}
      </div>
      <div className="rounded-xl border border-white/10 p-4">
        <div className="flex justify-between gap-2 mb-2"><div className="text-xs font-bold uppercase tracking-widest text-orange-500">Subject</div><CopyBtn text={subject} /></div>
        <p className="text-white mb-4">{subject}</p>
        <div className="flex justify-between gap-2 mb-2"><div className="text-xs font-bold uppercase tracking-widest text-orange-500">Email</div><CopyBtn text={body} /></div>
        <pre className="whitespace-pre-wrap text-gray-300 font-sans">{body}</pre>
      </div>
      <p className="text-xs text-gray-500 mt-3">{"{first}"} stays as a merge field if you leave it as "there"; replace it with your email tool's first-name tag.</p>
      <NextStep text="That's one of eleven touches." />
    </div>
  );
}

// ── Time zone converter ──────────────────────────────────────────────────────
const ZONES = [
  ["America/Los_Angeles", "Los Angeles"], ["America/New_York", "New York"], ["America/Sao_Paulo", "São Paulo"], ["Europe/London", "London"],
  ["Europe/Berlin", "Berlin"], ["Africa/Lagos", "Lagos"], ["Asia/Dubai", "Dubai"], ["Asia/Kolkata", "Mumbai / Delhi"],
  ["Asia/Singapore", "Singapore"], ["Asia/Tokyo", "Tokyo"], ["Australia/Sydney", "Sydney"],
];

export function TimeZoneConverter() {
  const [start, setStart] = useState(defaultStart());
  const d = new Date(start);
  const valid = !Number.isNaN(d.getTime());
  const rows = valid ? ZONES.map(([tz, city]) => {
    const parts = new Intl.DateTimeFormat("en-US", { timeZone: tz, weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", hour12: true, timeZoneName: "short" }).formatToParts(d);
    const hour = Number(new Intl.DateTimeFormat("en-US", { timeZone: tz, hour: "numeric", hour12: false }).format(d)) % 24;
    const text = parts.map((p) => p.value).join("");
    return { tz, city, text, hour, good: hour >= 8 && hour < 20, ok: hour >= 6 && hour < 22 };
  }) : [];
  const share = rows.map((r) => `${r.city}: ${r.text}`).join("\n");
  return (
    <div>
      <Field label="Webinar start (your local time)"><input className={inputCls} type="datetime-local" value={start} onChange={(x) => setStart(x.target.value)} /></Field>
      {valid && (
        <>
          <div className="overflow-x-auto rounded-2xl border border-white/10 mt-5">
            <table className="w-full text-sm"><thead><tr className="bg-white/5"><th className="text-left p-3">City</th><th className="text-left p-3">Local time</th><th className="text-left p-3">Reasonable hour?</th></tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.tz} className="border-t border-white/5"><td className="p-3 text-white">{r.city}</td><td className="p-3 text-gray-300">{r.text}</td>
                  <td className={`p-3 ${r.good ? "text-green-400" : r.ok ? "text-yellow-400" : "text-red-400"}`}>{r.good ? "Yes (8am to 8pm)" : r.ok ? "Early or late" : "Middle of the night"}</td></tr>
              ))}</tbody></table>
          </div>
          <div className="mt-3"><CopyBtn text={`${share}`} label="Copy all times" /></div>
        </>
      )}
      <p className="text-xs text-gray-500 mt-3">Uses your browser's time zone database, so daylight saving is handled for the date you pick.</p>
      <NextStep text="Show every registrant the time in their own zone with a calendar invite." />
    </div>
  );
}

// ── WhatsApp / SMS reminder generator ────────────────────────────────────────
const SMS_TOUCHES = {
  day: { label: "1 day before", text: "Hi {first}, reminder: {title} is tomorrow at {when}. Your link: {link}" },
  hour: { label: "1 hour before", text: "Hi {first}, we go live in 60 minutes: {title}. Join here: {link}" },
  start: { label: "At start time", text: "We're live now: {title}. Join here: {link}" },
  noshow: { label: "No-show follow-up", text: "Hi {first}, sorry we missed you at {title}. Here's the replay: {replay}" },
};

export function WhatsappReminderGenerator() {
  const [f, setF] = useState({ title: "Webinar title", when: "11:00 AM ET", link: "https://", replay: "https://", first: "" });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const fill = (s) => s.replace(/\{first\}/g, f.first.trim() || "there").replace(/\{(\w+)\}/g, (m, k) => (f[k] && String(f[k]).trim() ? f[k] : m));
  return (
    <div>
      <div className="grid sm:grid-cols-2 gap-4 mb-5">
        <Field label="Webinar title"><input className={inputCls} value={f.title} onChange={set("title")} /></Field>
        <Field label="Start time (with zone)"><input className={inputCls} value={f.when} onChange={set("when")} /></Field>
        <Field label="Join link"><input className={inputCls} value={f.link} onChange={set("link")} /></Field>
        <Field label="Replay link (for no-shows)"><input className={inputCls} value={f.replay} onChange={set("replay")} /></Field>
      </div>
      <div className="space-y-3">{Object.entries(SMS_TOUCHES).map(([k, v]) => {
        const text = fill(v.text);
        return (
          <div key={k} className="rounded-xl border border-white/10 p-4">
            <div className="flex justify-between gap-2 mb-1"><div className="text-xs font-bold uppercase tracking-widest text-orange-500">{v.label}</div>
              <div className="flex gap-2 items-center"><span className={`text-xs ${text.length > 160 ? "text-yellow-400" : "text-gray-500"}`}>{text.length} characters</span><CopyBtn text={text} />
                <a href={`https://wa.me/?text=${encodeURIComponent(text)}`} target="_blank" rel="noreferrer" className="bg-white/10 hover:bg-white/20 text-white text-sm px-3 py-1.5 rounded-lg">Open in WhatsApp</a></div></div>
            <p className="text-gray-300">{text}</p>
          </div>
        );
      })}</div>
      <p className="text-xs text-gray-500 mt-3">Only message people who agreed to receive WhatsApp or SMS messages from you. Over 160 characters, a text may be split into several.</p>
      <NextStep text="Sending these by hand to every registrant doesn't scale." />
    </div>
  );
}

export const MORE_WIDGETS = {
  "webinar-calendar-invite-generator": CalendarInviteGenerator,
  "webinar-reminder-email-generator": ReminderEmailGenerator,
  "webinar-time-zone-converter": TimeZoneConverter,
  "webinar-whatsapp-reminder-generator": WhatsappReminderGenerator,
};
