import { useCallback, useEffect, useMemo, useState } from "react";
import { Check, Loader2, Mail, Search, Trash2, Users, X } from "@/components/Icons";
import { api, fmtDate } from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { exportCsvToGoogleSheet } from "@/lib/google";

// Contacts + communication dashboard. One row per person across all webinars of the workspace,
// built from invite lists, registrants, attendance and the message log (Brevo webhook events).
// Everything shown is real data; "Not contacted" means we have no send on record.

const card = { border: "1px solid var(--border)", background: "var(--bg-surface)", boxShadow: "var(--shadow-sm)" };
const BAND = {
  hot: { label: "Hot", fg: "#B45309", bg: "rgba(245,158,11,.15)" },
  warm: { label: "Warm", fg: "#0369A1", bg: "rgba(14,165,233,.14)" },
  cold: { label: "Cold", fg: "var(--text-muted)", bg: "var(--bg-elevated)" },
};
const DOT = { clicked: "#10B981", opened: "#10B981", delivered: "#34D399", sent: "#9CA3AF", deferred: "#F59E0B",
  failed: "#EF4444", bounced: "#EF4444", unsubscribed: "#F59E0B" };
const STATUS_LABEL = { clicked: "Clicked", opened: "Opened", delivered: "Delivered", sent: "Sent", failed: "Failed",
  bounced: "Bounced", unsubscribed: "Unsubscribed", not_contacted: "Not contacted" };
const STATUS_FILTERS = ["not_contacted", "sent", "delivered", "opened", "clicked", "failed", "bounced", "unsubscribed"];
const TEMPLATES = {
  clicked_not_registered: ["Still want a seat?", "Hi {{first_name}},\n\nYou looked at the invite, so I saved you a seat. It takes 20 seconds to register and you get the recording even if you can't make it live.\n\nWant me to hold your spot?"],
  invited_silent: ["A quick question before the webinar", "Hi {{first_name}},\n\nI'll keep this short. We're running a live session soon and I think it fits what you're working on. What's the one thing you'd want answered in it? Reply and I'll make sure we cover it."],
  registered_quiet: ["You're in. Here's how to join", "Hi {{first_name}},\n\nYou're registered, great. Add it to your calendar now so it doesn't slip. What's the one question you want answered live? Reply and we'll cover it."],
  noshow_retarget: ["Sorry we missed you. Here's the replay", "Hi {{first_name}},\n\nWe missed you live. The replay is ready, and the next session is coming up. Want a seat?"],
  past_attendees: ["You're invited to the next one", "Hi {{first_name}},\n\nYou joined us last time, thank you. The next session is open for registration and I'd love to see you there. Want a seat?"],
};
const errText = (e, d = "Something went wrong") => {
  const x = e?.response?.data?.detail;
  return typeof x === "string" ? x : d;
};

function Dots({ dots }) {
  if (!dots.length) return <span className="text-xs" style={{ color: "var(--text-muted)" }}>Not contacted</span>;
  return (
    <span className="inline-flex items-center gap-1" data-testid="msg-dots">
      {dots.map((d, i) => (
        <span key={i} className="w-2.5 h-2.5 rounded-full" title={`${d.channel}${d.touch_num ? ` touch ${d.touch_num}` : ""}: ${d.status}`}
          style={{ background: DOT[d.status] || "#9CA3AF" }} />
      ))}
    </span>
  );
}

function ScoreBadge({ score, band }) {
  const b = BAND[band];
  return <span className="px-2 py-0.5 rounded-md text-xs font-semibold" style={{ color: b.fg, background: b.bg }}
    title="Engagement score, 0 to 100">{score}</span>;
}

function Chip({ active, onClick, children, tone, testId }) {
  return (
    <button onClick={onClick} data-testid={testId}
      className="px-2.5 py-1 rounded-lg text-xs font-medium transition-colors"
      style={{ border: `1px solid ${active ? "#ea580c" : "var(--border)"}`, background: active ? "#ea580c" : "var(--bg-surface)",
        color: active ? "#fff" : tone || "var(--text-secondary)" }}>{children}</button>
  );
}

function Modal({ title, onClose, children, wide }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" style={{ background: "rgba(0,0,0,.45)" }} onClick={onClose}>
      <div className={`rounded-2xl p-5 w-full ${wide ? "max-w-2xl" : "max-w-md"} max-h-[88vh] overflow-auto`}
        style={{ ...card, background: "var(--bg-surface)" }} onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-3">
          <h3 className="font-semibold" style={{ color: "var(--text-primary)" }}>{title}</h3>
          <button onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

const inputCls = "w-full rounded-lg px-3 py-2 text-sm outline-none";
const inputStyle = { border: "1px solid var(--border)", background: "var(--bg-base)", color: "var(--text-primary)" };
const btn = "px-3 py-1.5 rounded-lg text-sm font-medium disabled:opacity-50";

function TagEditor({ tags, onChange }) {
  const [v, setV] = useState("");
  const add = () => { const t = v.trim(); if (t && !tags.includes(t)) onChange([...tags, t]); setV(""); };
  return (
    <div>
      <div className="flex flex-wrap gap-1.5 mb-2">
        {tags.map(t => (
          <span key={t} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs"
            style={{ background: "rgba(234,88,12,.12)", color: "#c2410c" }}>
            {t}<button aria-label={`Remove ${t}`} onClick={() => onChange(tags.filter(x => x !== t))}><X size={11} /></button>
          </span>
        ))}
      </div>
      <input className={inputCls} style={inputStyle} placeholder="Add a tag and press Enter" value={v}
        onChange={e => setV(e.target.value)} onKeyDown={e => e.key === "Enter" && (e.preventDefault(), add())}
        data-testid="contact-tag-input" />
    </div>
  );
}

function Detail({ email, onClose, onChanged }) {
  const [d, setD] = useState(null);
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const load = useCallback(() => api.get("/contacts/detail", { params: { email } })
    .then(r => { setD(r.data); setNotes(r.data.notes || ""); })
    .catch(e => { toast.error(errText(e)); onClose(); }), [email, onClose]);
  useEffect(() => { load(); }, [load]);
  const patch = async (body) => {
    setSaving(true);
    try { const r = await api.patch("/contacts/detail", body, { params: { email } }); setD(r.data); onChanged(); }
    catch (e) { toast.error(errText(e)); } finally { setSaving(false); }
  };
  return (
    <Modal title={d ? d.name : "Contact"} onClose={onClose} wide>
      {!d ? <Loader2 className="animate-spin" /> : (
        <div className="space-y-4 text-sm" data-testid="contact-detail">
          <div className="flex flex-wrap items-center gap-3">
            <ScoreBadge score={d.score} band={d.band} />
            <span style={{ color: "var(--text-secondary)" }}>{d.email}{d.phone ? ` · ${d.phone}` : ""}</span>
            {d.auto_tags.map(t => <span key={t} className="text-xs px-2 py-0.5 rounded-md" style={{ background: "var(--bg-elevated)", color: "var(--text-secondary)" }}>{t}</span>)}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center">
            {[["Sent", d.messages.sent], ["Delivered", d.messages.delivered], ["Clicked", d.messages.clicked], ["Webinars", d.webinars]].map(([l, n]) => (
              <div key={l} className="rounded-lg py-2" style={{ background: "var(--bg-elevated)" }}>
                <div className="text-lg font-semibold" style={{ color: "var(--text-primary)" }}>{n}</div>
                <div className="text-xs" style={{ color: "var(--text-muted)" }}>{l}</div>
              </div>))}
          </div>
          <div>
            <div className="font-medium mb-1.5" style={{ color: "var(--text-primary)" }}>Tags</div>
            <TagEditor tags={d.tags} onChange={tags => patch({ tags })} />
          </div>
          <div>
            <div className="font-medium mb-1.5" style={{ color: "var(--text-primary)" }}>Notes</div>
            <textarea className={inputCls} style={inputStyle} rows={2} value={notes} onChange={e => setNotes(e.target.value)}
              onBlur={() => notes !== (d.notes || "") && patch({ notes })} placeholder="Private notes about this person" />
          </div>
          <div>
            <div className="font-medium mb-1.5" style={{ color: "var(--text-primary)" }}>Webinars</div>
            {d.webinar_list.length === 0 ? <div style={{ color: "var(--text-muted)" }}>None</div> : d.webinar_list.map(w => (
              <div key={w.id} className="flex justify-between py-1" style={{ borderBottom: "1px solid var(--border)" }}>
                <span style={{ color: "var(--text-primary)" }}>{w.title}</span>
                <span style={{ color: "var(--text-muted)" }}>
                  {w.registered ? (w.attendance === "attended" ? "Attended" : w.attendance === "no_show" ? "Registered, no-show" : "Registered") : "Invited"}
                  {w.unsubscribed ? " · unsubscribed" : ""}
                </span>
              </div>))}
          </div>
          <div>
            <div className="font-medium mb-1.5" style={{ color: "var(--text-primary)" }}>Communication timeline</div>
            {d.timeline.length === 0 ? <div style={{ color: "var(--text-muted)" }}>Nothing yet</div> : (
              <ol className="space-y-2" data-testid="contact-timeline">
                {d.timeline.map((t, i) => (
                  <li key={i} className="flex gap-3">
                    <span className="mt-1.5 w-2.5 h-2.5 rounded-full shrink-0"
                      style={{ background: t.kind === "message" ? (DOT[t.status] || "#9CA3AF") : t.kind === "attended" ? "#10B981" : t.kind === "unsubscribed" || t.kind === "no_show" ? "#F59E0B" : "#6366F1" }} />
                    <div className="min-w-0">
                      <div style={{ color: "var(--text-primary)" }}>
                        {t.title}{t.kind === "message" ? <span className="ml-2 text-xs" style={{ color: "var(--text-muted)" }}>{STATUS_LABEL[t.status] || t.status}</span> : null}
                      </div>
                      <div className="text-xs" style={{ color: "var(--text-muted)" }}>
                        {fmtDate(t.at)}{t.webinar ? ` · ${t.webinar}` : ""}
                        {t.events?.length ? ` · ${t.events.map(e => e.event).join(" → ")}` : ""}
                      </div>
                      {t.error ? <div className="text-xs" style={{ color: "#DC2626" }}>{t.error}</div> : null}
                    </div>
                  </li>))}
              </ol>)}
          </div>
          {saving ? <Loader2 size={14} className="animate-spin" /> : null}
        </div>)}
    </Modal>
  );
}

function QuickSend({ emails, onClose, onDone, preset }) {
  const [subject, setSubject] = useState(preset?.[0] || "");
  const [body, setBody] = useState(preset?.[1] || "Hi {{first_name}},\n\n");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      const r = await api.post("/contacts/quick-send", { emails, subject, body });
      toast.success(`Sending to ${r.data.queued} contact${r.data.queued === 1 ? "" : "s"}` +
        (r.data.skipped ? `. Skipped ${r.data.skipped} (unsubscribed or bounced)` : "") +
        (r.data.held_by_limit ? `. ${r.data.held_by_limit} held by your daily email limit` : ""));
      onDone();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  return (
    <Modal title={`Quick send to ${emails.length} contact${emails.length === 1 ? "" : "s"}`} onClose={onClose}>
      <div className="space-y-3 text-sm">
        <input className={inputCls} style={inputStyle} placeholder="Subject" value={subject} onChange={e => setSubject(e.target.value)} data-testid="quick-subject" />
        <textarea className={inputCls} style={inputStyle} rows={8} value={body} onChange={e => setBody(e.target.value)} data-testid="quick-body" />
        <p className="text-xs" style={{ color: "var(--text-muted)" }}>
          Goes by email in your brand, through your own email provider. {"{{first_name}}"} is filled in per person.
          Unsubscribed and bounced contacts are skipped. Counts toward your daily email limit.
        </p>
        <div className="flex justify-end gap-2">
          <button className={btn} onClick={onClose}>Cancel</button>
          <button className={btn} style={{ background: "#ea580c", color: "#fff" }} disabled={busy || !subject.trim() || !body.trim()} onClick={go} data-testid="quick-send-go">
            {busy ? "Sending…" : "Send"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

function AddToWebinar({ emails, onClose, onDone }) {
  const [list, setList] = useState(null);
  const [wid, setWid] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get("/webinars").then(r => { const w = r.data.webinars || r.data; setList(w); if (w[0]) setWid(w[0].id); }).catch(() => setList([])); }, []);
  const go = async () => {
    setBusy(true);
    try {
      const r = await api.post("/contacts/bulk", { action: "add_to_webinar", emails, webinar_id: wid });
      toast.success(`Added to invite list${r.data.already_registered ? `. ${r.data.already_registered} already registered` : ""}`);
      onDone();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  return (
    <Modal title="Add to a webinar (invite list)" onClose={onClose}>
      {!list ? <Loader2 className="animate-spin" /> : list.length === 0 ? <p className="text-sm">No webinars yet.</p> : (
        <div className="space-y-3 text-sm">
          <select className={inputCls} style={inputStyle} value={wid} onChange={e => setWid(e.target.value)} data-testid="add-webinar-select">
            {list.map(w => <option key={w.id} value={w.id}>{w.title}</option>)}
          </select>
          <p className="text-xs" style={{ color: "var(--text-muted)" }}>They join that webinar's invite list and get its invite emails. People already registered or unsubscribed are left alone.</p>
          <div className="flex justify-end gap-2">
            <button className={btn} onClick={onClose}>Cancel</button>
            <button className={btn} style={{ background: "#ea580c", color: "#fff" }} disabled={busy || !wid} onClick={go}>Add {emails.length}</button>
          </div>
        </div>)}
    </Modal>
  );
}

export default function Contacts() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState(""); const [qInput, setQInput] = useState("");
  const [tag, setTag] = useState(""); const [band, setBand] = useState(""); const [status, setStatus] = useState("");
  const [source, setSource] = useState(""); const [segment, setSegment] = useState(""); const [segEmails, setSegEmails] = useState(null); const [sort, setSort] = useState("added"); const [page, setPage] = useState(1);
  const [sel, setSel] = useState(new Set());
  const [modal, setModal] = useState(null);
  const [open, setOpen] = useState(null);

  const load = useCallback(() => {
    setLoading(true);
    api.get("/contacts", { params: { q, tag, band, status, source, segment, sort, page, limit: 50 } })
      .then(r => setData(r.data)).catch(e => toast.error(errText(e, "Couldn't load contacts"))).finally(() => setLoading(false));
  }, [q, tag, band, status, source, segment, sort, page]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { setPage(1); setSel(new Set()); }, [q, tag, band, status, source, segment, sort]);

  const rows = data?.contacts || [];
  const pickedAll = rows.length > 0 && rows.every(r => sel.has(r.email));
  const emails = useMemo(() => [...sel], [sel]);
  const toggle = (e) => setSel(s => { const n = new Set(s); n.has(e) ? n.delete(e) : n.add(e); return n; });
  const clear = () => { setQ(""); setQInput(""); setTag(""); setBand(""); setStatus(""); setSource(""); setSegment(""); };
  const filtered = q || tag || band || status || source || segment;
  const csvText = () => {
    const esc = v => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const head = ["Name", "Email", "Phone", "Tags", "Score", "Source", "Added", "Message status"];
    return [head.join(",")].concat(rows.map(r => [r.name, r.email, r.phone, [...r.tags, ...r.auto_tags].join("; "), r.score, r.source.join("; "), r.added_at, STATUS_LABEL[r.msg_status]].map(esc).join(","))).join("\n");
  };
  const exportCsv = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csvText()], { type: "text/csv" }));
    a.download = "contacts.csv"; a.click();
  };
  const [sheetBusy, setSheetBusy] = useState(false);
  const exportSheet = async () => {
    setSheetBusy(true);
    try {
      const url = await exportCsvToGoogleSheet(`ShowUp AI contacts ${new Date().toISOString().slice(0, 10)}`, csvText(), user?.email);
      toast.success("Saved to your Google Drive", { action: { label: "Open Sheet", onClick: () => window.open(url, "_blank", "noopener") } });
      window.open(url, "_blank", "noopener");
    } catch (e) { toast.error(e.message || "Google Sheets export failed"); }
    finally { setSheetBusy(false); }
  };
  const messageSegment = async () => {
    try {
      const r = await api.get("/contacts", { params: { segment, limit: 200 } });
      setSegEmails(r.data.contacts.map(c => c.email)); setModal("seg");
    } catch (e) { toast.error(errText(e)); }
  };
  const afterBulk = () => { setModal(null); setSel(new Set()); load(); };

  const bulk = async (body, okMsg) => {
    try { await api.post("/contacts/bulk", { ...body, emails }); toast.success(okMsg); afterBulk(); }
    catch (e) { toast.error(errText(e)); }
  };
  const addTag = () => {
    const t = window.prompt("Tag to add to the selected contacts");
    if (t && t.trim()) bulk({ action: "add_tag", tag: t }, `Tagged ${emails.length}`);
  };
  const del = () => {
    if (window.confirm(`Remove ${emails.length} contact(s) from all invite lists and registrations in this workspace? This can't be undone.`))
      bulk({ action: "delete" }, "Removed");
  };
  const s = data?.summary;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.limit)) : 1;

  return (
    <div className="space-y-5" data-testid="contacts-page">
      <div>
        <h1 className="text-2xl font-semibold" style={{ color: "var(--text-primary)" }}>Contacts</h1>
        <p className="text-sm" style={{ color: "var(--text-secondary)" }}>Everyone on your invite lists and registrations, with what you sent them and how they responded.</p>
      </div>

      {s ? (
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
          {[["Contacts", s.contacts], ["Registered", s.registered], ["Attended", s.attended], ["Contacted", s.contacted], ["Clicked a link", s.clicked]].map(([l, n]) => (
            <div key={l} className="rounded-xl p-3" style={card}>
              <div className="text-2xl font-semibold" style={{ color: "var(--text-primary)" }}>{n}</div>
              <div className="text-xs" style={{ color: "var(--text-muted)" }}>{l}</div>
            </div>))}
        </div>) : null}

      {data?.segments?.some(g => g.count) ? (
        <div data-testid="grow-segments">
          <div className="text-sm font-semibold mb-2" style={{ color: "var(--text-primary)" }}>Grow your webinar: who to message next</div>
          <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-3">
            {data.segments.map(g => (
              <button key={g.key} onClick={() => setSegment(segment === g.key ? "" : g.key)} data-testid={`segment-${g.key}`}
                className="text-left rounded-xl p-3 transition-colors"
                style={{ ...card, outline: segment === g.key ? "2px solid #ea580c" : "none", opacity: g.count ? 1 : .55 }}>
                <div className="text-[10px] uppercase tracking-wide font-semibold" style={{ color: g.goal === "attendance" ? "#0369A1" : "#c2410c" }}>
                  {g.goal === "attendance" ? "Raise attendance" : "Raise registrations"}
                </div>
                <div className="text-xl font-semibold" style={{ color: "var(--text-primary)" }}>{g.count}</div>
                <div className="text-sm font-medium" style={{ color: "var(--text-primary)" }}>{g.label}</div>
                <div className="text-xs mt-1" style={{ color: "var(--text-muted)" }}>{g.hint}</div>
              </button>))}
          </div>
          {segment ? (
            <div className="mt-2 flex items-center gap-2 text-sm">
              <button className={btn} style={{ background: "#ea580c", color: "#fff" }} onClick={messageSegment} data-testid="message-segment">
                <Mail size={13} className="inline mr-1" />Message this list ({data.segments.find(g => g.key === segment)?.count})
              </button>
              <span style={{ color: "var(--text-muted)" }}>Opens a ready-made email you can edit before sending.</span>
            </div>) : null}
        </div>) : null}

      <div className="rounded-2xl p-4 space-y-3" style={card}>
        <form className="flex flex-wrap gap-2" onSubmit={e => { e.preventDefault(); setQ(qInput.trim()); }}>
          <div className="relative flex-1 min-w-[220px]">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2" style={{ color: "var(--text-muted)" }} />
            <input className={`${inputCls} pl-9`} style={inputStyle} placeholder="Search by name, phone, or email…" value={qInput}
              onChange={e => setQInput(e.target.value)} data-testid="contacts-search" />
          </div>
          <select className="rounded-lg px-3 py-2 text-sm" style={inputStyle} value={band} onChange={e => setBand(e.target.value)} data-testid="filter-score">
            <option value="">All scores</option>
            <option value="hot">Hot (70+){data ? ` · ${data.bands.hot}` : ""}</option>
            <option value="warm">Warm (40–69){data ? ` · ${data.bands.warm}` : ""}</option>
            <option value="cold">Cold (under 40){data ? ` · ${data.bands.cold}` : ""}</option>
          </select>
          <select className="rounded-lg px-3 py-2 text-sm" style={inputStyle} value={status} onChange={e => setStatus(e.target.value)} data-testid="filter-status">
            <option value="">Any message status</option>
            {STATUS_FILTERS.map(k => <option key={k} value={k}>{STATUS_LABEL[k]}</option>)}
          </select>
          <select className="rounded-lg px-3 py-2 text-sm" style={inputStyle} value={source} onChange={e => setSource(e.target.value)}>
            <option value="">All sources</option>
            {(data?.sources || []).map(x => <option key={x.source} value={x.source}>{x.source} ({x.count})</option>)}
          </select>
          <select className="rounded-lg px-3 py-2 text-sm" style={inputStyle} value={sort} onChange={e => setSort(e.target.value)}>
            <option value="added">Newest first</option><option value="score">Highest score</option>
            <option value="activity">Recent activity</option><option value="name">Name A–Z</option>
          </select>
          <button className={btn} style={{ background: "#1d4ed8", color: "#fff" }} type="submit">Search</button>
          {filtered ? <button type="button" className={btn} style={{ background: "var(--bg-elevated)" }} onClick={clear}>Clear</button> : null}
        </form>
        {data && (data.auto_tags.length || data.tags.length) ? (
          <div className="flex flex-wrap items-center gap-1.5" data-testid="tag-filters">
            <span className="text-xs mr-1" style={{ color: "var(--text-muted)" }}>Filter by tag:</span>
            {data.auto_tags.map(t => <Chip key={t.tag} active={tag === t.tag} onClick={() => setTag(tag === t.tag ? "" : t.tag)} tone="#c2410c">⚡ {t.tag} · {t.count}</Chip>)}
            {data.tags.map(t => <Chip key={t.tag} active={tag === t.tag} onClick={() => setTag(tag === t.tag ? "" : t.tag)}>{t.tag} · {t.count}</Chip>)}
          </div>) : null}
      </div>

      <div className="rounded-2xl" style={card}>
        <div className="flex flex-wrap items-center gap-2 p-4">
          <h2 className="font-semibold mr-auto" style={{ color: "var(--text-primary)" }}>Contacts ({data?.total ?? 0})</h2>
          <button className={btn} style={{ background: "var(--bg-elevated)" }} onClick={() => setSel(pickedAll ? new Set() : new Set(rows.map(r => r.email)))} data-testid="select-all">
            {pickedAll ? "Unselect all" : "Select all"}
          </button>
          <button className={btn} style={{ background: "rgba(220,38,38,.1)", color: "#DC2626" }} disabled={!sel.size} onClick={del} data-testid="bulk-delete">Delete selected</button>
          <button className={btn} style={{ background: "var(--bg-elevated)" }} disabled={!sel.size} onClick={addTag} data-testid="bulk-tag">Add tag</button>
          <button className={btn} style={{ background: "#1d4ed8", color: "#fff" }} disabled={!sel.size} onClick={() => setModal("send")} data-testid="bulk-send">
            <Mail size={13} className="inline mr-1" />Quick send
          </button>
          <button className={btn} style={{ background: "var(--bg-elevated)" }} onClick={exportCsv} data-testid="export-csv">Export CSV</button>
          <button className={btn} style={{ background: "var(--bg-elevated)" }} onClick={exportSheet} disabled={sheetBusy || !rows.length} data-testid="export-google-sheets">{sheetBusy ? "Saving to Sheets…" : "Export to Google Sheets"}</button>
          <button className={btn} style={{ background: "var(--bg-elevated)" }} disabled={!sel.size} onClick={() => setModal("webinar")} data-testid="bulk-webinar">Add to webinar</button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="contacts-table">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide" style={{ color: "var(--text-muted)", borderTop: "1px solid var(--border)", borderBottom: "1px solid var(--border)" }}>
                <th className="p-3 w-8"><input type="checkbox" checked={pickedAll} onChange={() => setSel(pickedAll ? new Set() : new Set(rows.map(r => r.email)))} aria-label="Select all" /></th>
                <th className="p-3">Contact</th><th className="p-3">Phone</th><th className="p-3">Tags</th><th className="p-3">Score</th>
                <th className="p-3">Source</th><th className="p-3">Added</th><th className="p-3">Msg status</th><th className="p-3">Opened</th><th className="p-3" />
              </tr>
            </thead>
            <tbody>
              {loading && !rows.length ? <tr><td colSpan={10} className="p-8 text-center"><Loader2 className="animate-spin inline" /></td></tr> : null}
              {!loading && !rows.length ? (
                <tr><td colSpan={10} className="p-10 text-center" style={{ color: "var(--text-muted)" }}>
                  <Users className="inline mb-1" /><div>{filtered ? "No contacts match these filters." : "No contacts yet. Add an invite list or share a registration link from a webinar."}</div>
                </td></tr>) : null}
              {rows.map(r => (
                <tr key={r.email} data-testid="contact-row" style={{ borderBottom: "1px solid var(--border)", background: sel.has(r.email) ? "rgba(234,88,12,.06)" : undefined }}>
                  <td className="p-3"><input type="checkbox" checked={sel.has(r.email)} onChange={() => toggle(r.email)} aria-label={`Select ${r.name}`} /></td>
                  <td className="p-3">
                    <div className="font-medium" style={{ color: "var(--text-primary)" }}>{r.name}</div>
                    <div className="text-xs" style={{ color: "var(--text-muted)" }}>{r.email}</div>
                  </td>
                  <td className="p-3 whitespace-nowrap" style={{ color: "var(--text-secondary)" }}>{r.phone || "—"}</td>
                  <td className="p-3">
                    <div className="flex flex-col gap-0.5 text-xs">
                      {r.tags.map(t => <span key={t} style={{ color: "#1d4ed8" }}>{t}</span>)}
                      {r.auto_tags.slice(0, 3).map(t => <span key={t} style={{ color: "#c2410c" }}>⚡ {t}</span>)}
                    </div>
                  </td>
                  <td className="p-3"><ScoreBadge score={r.score} band={r.band} /></td>
                  <td className="p-3" style={{ color: "var(--text-secondary)" }}>{r.source.join(", ") || "—"}</td>
                  <td className="p-3 whitespace-nowrap" style={{ color: "var(--text-secondary)" }}>{r.added_at ? new Date(r.added_at).toLocaleDateString("en-GB", { dateStyle: "medium" }) : "—"}</td>
                  <td className="p-3"><Dots dots={r.dots} /></td>
                  <td className="p-3 whitespace-nowrap" style={{ color: "var(--text-secondary)" }}>
                    {r.open_rate === null ? "—" : <>{r.open_rate}%<div className="text-xs" style={{ color: "var(--text-muted)" }}>{r.messages.opened}/{r.messages.sent}</div></>}
                  </td>
                  <td className="p-3 whitespace-nowrap">
                    <button className="px-2.5 py-1 rounded-md text-xs mr-1" style={{ border: "1px solid var(--border)" }} onClick={() => setOpen(r.email)} data-testid="contact-view">View</button>
                    <button className="px-2 py-1 rounded-md text-xs" style={{ border: "1px solid rgba(220,38,38,.4)", color: "#DC2626" }} aria-label="Delete"
                      onClick={() => { if (window.confirm(`Remove ${r.email} from this workspace?`)) api.post("/contacts/bulk", { action: "delete", emails: [r.email] }).then(() => { toast.success("Removed"); load(); }).catch(e => toast.error(errText(e))); }}>
                      <Trash2 size={12} />
                    </button>
                  </td>
                </tr>))}
            </tbody>
          </table>
        </div>
        {pages > 1 ? (
          <div className="flex items-center justify-end gap-2 p-3 text-sm">
            <button className={btn} style={{ background: "var(--bg-elevated)" }} disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
            <span style={{ color: "var(--text-muted)" }}>Page {page} of {pages}</span>
            <button className={btn} style={{ background: "var(--bg-elevated)" }} disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
          </div>) : null}
        <p className="px-4 pb-3 text-xs" style={{ color: "var(--text-muted)" }}>
          Score: registered +35, attended +30, clicked +15, delivered +5, opened +5 (opens are unreliable). Hot 70+, warm 40–69. Delivered, clicked and bounced need your Brevo webhook (Status tab of any webinar). Email and LinkedIn only; WhatsApp isn't connected.
        </p>
      </div>

      {open ? <Detail email={open} onClose={() => setOpen(null)} onChanged={load} /> : null}
      {modal === "send" ? <QuickSend emails={emails} onClose={() => setModal(null)} onDone={afterBulk} /> : null}
      {modal === "seg" && segEmails ? <QuickSend emails={segEmails} preset={TEMPLATES[segment]} onClose={() => setModal(null)} onDone={afterBulk} /> : null}
      {modal === "webinar" ? <AddToWebinar emails={emails} onClose={() => setModal(null)} onDone={afterBulk} /> : null}
    </div>
  );
}
