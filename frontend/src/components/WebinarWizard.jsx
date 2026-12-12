import { useEffect, useMemo, useState } from "react";
import { Check, Loader2, X } from "@/components/Icons";
import { api } from "@/lib/api";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { wallToUtcISO, importedToWall, TIMEZONES } from "@/lib/tz";

// Three steps: 1 the session (paste a link and we fill it in), 2 who to invite, 3 launch.
// Uses the same APIs as the older forms; "detailed form" below still opens them.

const KNOWN = /zoom\.us|meet\.google|teams\.(microsoft|live)|webex|whereby|calendly|streamyard|eventbrite|lu\.ma|hopin|airmeet|linkedin\.com|circle\.so/i;
const inp = "w-full rounded-lg px-3 py-2 text-sm outline-none";
const inpStyle = { border: "1px solid var(--border)", background: "var(--bg-surface)", color: "var(--text-primary)" };
const errText = (e, d) => (typeof e?.response?.data?.detail === "string" ? e.response.data.detail : d);

function parseEmails(text) {
  const seen = new Set(); const out = [];
  for (const line of text.split(/\r?\n/)) {
    const m = line.match(/[^\s,;<>"']+@[^\s,;<>"']+\.[^\s,;<>"']+/);
    if (!m) continue;
    const email = m[0].toLowerCase();
    if (seen.has(email)) continue;
    seen.add(email);
    const name = line.replace(m[0], "").replace(/[,;<>"'\t]+/g, " ").trim();
    out.push({ name: name || "", email });
  }
  return out;
}

function Field({ label, hint, children }) {
  return (
    <label className="block">
      <span className="block text-xs font-semibold mb-1" style={{ color: "var(--text-secondary)" }}>{label}</span>
      {children}
      {hint ? <span className="block text-xs mt-1" style={{ color: "var(--text-muted)" }}>{hint}</span> : null}
    </label>
  );
}

export default function WebinarWizard({ open, onClose, onDetailed }) {
  const nav = useNavigate();
  const [step, setStep] = useState(1);
  const [link, setLink] = useState("");
  const [fetching, setFetching] = useState(false);
  const [f, setF] = useState({ title: "", description: "", speaker: "", starts_at: "", timezone: "Europe/London", join_link: "", cover_image_url: "" });
  const [pasted, setPasted] = useState("");
  const [segs, setSegs] = useState([]);
  const [pick, setPick] = useState({});
  const [site, setSite] = useState("");
  const [brand, setBrand] = useState(null);
  const [approve, setApprove] = useState(true);
  const [busy, setBusy] = useState("");
  const [bannerFile, setBannerFile] = useState(null); const [bannerPrev, setBannerPrev] = useState("");
  const [ideas, setIdeas] = useState(null); const [ideaBusy, setIdeaBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    api.get("/contacts", { params: { limit: 1 } }).then(r => setSegs((r.data.segments || []).filter(s => s.count))).catch(() => {});
    api.get("/brand-kit").then(r => setBrand(r.data)).catch(() => setBrand({}));
  }, [open]);
  const emails = useMemo(() => parseEmails(pasted), [pasted]);
  const upd = k => e => setF({ ...f, [k]: e.target.value });
  const brandDone = !!(brand && (brand.has_logo || brand.logo_url || brand.name));
  if (!open) return null;

  const fetchLink = async () => {
    const u = link.trim();
    if (!u) return;
    setFetching(true);
    try {
      const d = (await api.post("/webinars/fetch-from-url", { url: u })).data;
      setF(p => ({ ...p, title: d.title || p.title, description: d.description || p.description, speaker: d.speaker || p.speaker,
        join_link: d.join_link || u, cover_image_url: d.cover_image_url || p.cover_image_url,
        starts_at: d.starts_at ? importedToWall(d.starts_at, p.timezone) : p.starts_at }));
      if (!KNOWN.test(u) && !site) { try { setSite(new URL(u).origin); } catch { /* ignore */ } }
      toast.success("Details filled in. Check them below.");
    } catch (e) {
      setF(p => ({ ...p, join_link: p.join_link || u }));
      toast.error(errText(e, "Couldn't read that link. Fill the details in by hand."));
    } finally { setFetching(false); }
  };

  const pickBanner = (file) => {
    if (!file) return;
    if (!file.type.startsWith("image/")) { toast.error("Pick an image file"); return; }
    if (file.size > 8 * 1024 * 1024) { toast.error("Image must be under 8MB"); return; }
    setBannerFile(file); setBannerPrev(URL.createObjectURL(file));
  };
  const clearBanner = () => { setBannerFile(null); setBannerPrev(""); setF(p => ({ ...p, cover_image_url: "" })); };
  const bannerSrc = bannerPrev || f.cover_image_url;
  const suggest = async () => {
    setIdeaBusy(true);
    try { setIdeas((await api.post("/webinars/title-ideas", { title: f.title, description: f.description })).data.ideas); }
    catch (e) { toast.error(errText(e, "Couldn't suggest titles")); } finally { setIdeaBusy(false); }
  };
  const hoursAway = f.starts_at ? (new Date(wallToUtcISO(f.starts_at, f.timezone)) - Date.now()) / 36e5 : null;
  const invitees = emails.length + Object.values(pick).filter(Boolean).length;
  const checks = [
    [!!f.title.trim() && !!f.starts_at, "Title and date set"],
    [hoursAway !== null && hoursAway >= 72, hoursAway !== null && hoursAway < 72 ? "Short notice: reminders whose time has passed are skipped, the rest go out in order" : "Enough lead time for the full reminder sequence"],
    [!!f.join_link.trim(), "Join link added (attendees get it in every reminder)"],
    [!!bannerSrc, bannerSrc ? "Banner added (sign-up page, emails and cards use it)" : "No banner yet. A banner makes the sign-up page and cards look like your event"],
    [!!f.speaker.trim(), "Speaker named (builds trust on the sign-up page)"],
    [invitees > 0, invitees > 0 ? "People to invite added" : "No one to invite yet. Registrations only come from your list and your posts"],
    [brandDone || !!site.trim(), brandDone ? "Your brand is set (emails and cards use it)" : "Brand: add your website below and we fetch the logo and colours"],
  ];

  const launch = async () => {
    setBusy("Creating your webinar…");
    try {
      if (!brandDone && site.trim()) {
        try { await api.post("/brand-kit/extract", { url: site.trim() }); } catch (e) { toast.error(errText(e, "Couldn't read the website for branding")); }
      }
      const r = await api.post("/webinars", { ...f, description: f.description.trim() || f.title,
        starts_at: wallToUtcISO(f.starts_at, f.timezone), registration_link: "" });
      const wid = r.data.id;
      if (bannerFile) {
        setBusy("Uploading your banner…");
        try { const fd = new FormData(); fd.append("file", bannerFile); await api.post(`/webinars/${wid}/banner`, fd); }
        catch (e) { toast.error(errText(e, "Couldn't use that banner. You can add it on the webinar page.")); }
      }
      let people = emails.map(e => ({ name: e.name || e.email, email: e.email }));
      for (const key of Object.keys(pick).filter(k => pick[k])) {
        const c = (await api.get("/contacts", { params: { segment: key, limit: 200 } })).data.contacts;
        people = people.concat(c.map(x => ({ name: x.name, email: x.email })));
      }
      if (people.length) {
        setBusy(`Adding ${people.length} people to the invite list…`);
        try { await api.post(`/webinars/${wid}/invitees/import`, people); } catch (e) { toast.error(errText(e, "Couldn't add some invitees")); }
      }
      if (approve) {
        setBusy("Writing your emails and posts…");
        for (let i = 0; i < 24; i++) {          // copy is written in the background, up to ~2 minutes
          const a = (await api.post(`/webinars/${wid}/touches/approve-all`, {})).data;
          if (!a.skipped_no_copy?.length) break;
          await new Promise(res => setTimeout(res, 5000));
        }
      }
      toast.success(approve ? "Launched: everything is approved and scheduled." : "Webinar created. Review and approve the plan.");
      onClose(); nav(`/app/webinars/${wid}`);
    } catch (e) { toast.error(errText(e, "Couldn't create the webinar")); setBusy(""); }
  };

  const can1 = f.title.trim() && f.starts_at;
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" data-testid="webinar-wizard">
      <div className="rounded-2xl w-full max-w-xl max-h-[92vh] overflow-auto p-6" style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)", boxShadow: "var(--shadow-lg)" }}>
        <div className="flex items-start justify-between mb-1">
          <h2 className="text-xl font-bold" style={{ color: "var(--text-primary)" }}>New webinar</h2>
          <button onClick={onClose} aria-label="Close" disabled={!!busy}><X size={18} /></button>
        </div>
        <div className="flex gap-1.5 mb-4">
          {["The session", "Who to invite", "Launch"].map((l, i) => (
            <div key={l} className="flex-1">
              <div className="h-1 rounded-full" style={{ background: step > i ? "#ea580c" : "var(--border)" }} />
              <div className="text-[11px] mt-1" style={{ color: step === i + 1 ? "var(--text-primary)" : "var(--text-muted)" }}>{i + 1}. {l}</div>
            </div>))}
        </div>

        {step === 1 && (
          <div className="space-y-3">
            <Field label="Paste the event link (Zoom, Teams, Circle, Luma, Eventbrite…)" hint="We read the title, date and description for you. Or skip and type them.">
              <div className="flex gap-2">
                <input className={inp} style={inpStyle} value={link} onChange={e => setLink(e.target.value)} placeholder="https://…" data-testid="wz-link"
                  onKeyDown={e => e.key === "Enter" && fetchLink()} />
                <button className="px-3 rounded-lg text-sm font-semibold text-white shrink-0" style={{ background: "#ea580c" }} onClick={fetchLink} disabled={fetching || !link.trim()} data-testid="wz-fetch">
                  {fetching ? <Loader2 size={14} className="animate-spin" /> : "Fill in"}
                </button>
              </div>
            </Field>
            <Field label="Title">
              <input className={inp} style={inpStyle} value={f.title} onChange={upd("title")} data-testid="wz-title" />
              <button type="button" className="text-xs font-semibold mt-1.5" style={{ color: "#ea580c" }} onClick={suggest} disabled={ideaBusy || !(f.title.trim() || f.description.trim())} data-testid="wz-suggest">
                {ideaBusy ? "Thinking…" : "✨ Make it more compelling"}
              </button>
              {ideas ? (
                <div className="mt-2 space-y-1.5" data-testid="wz-ideas">
                  {ideas.map(i => (
                    <button type="button" key={i.title} onClick={() => { setF({ ...f, title: i.title }); setIdeas(null); }}
                      className="block w-full text-left rounded-lg px-3 py-2 text-sm" style={{ border: "1px solid var(--border)", background: "var(--bg-surface)", color: "var(--text-primary)" }}>
                      {i.title}<span className="block text-[11px]" style={{ color: "var(--text-muted)" }}>{i.why} · {i.length} characters</span>
                    </button>))}
                </div>) : null}
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Date and time"><input type="datetime-local" className={inp} style={inpStyle} value={f.starts_at} onChange={upd("starts_at")} data-testid="wz-start" /></Field>
              <Field label="Timezone"><select className={inp} style={inpStyle} value={f.timezone} onChange={upd("timezone")}>{TIMEZONES.map(t => <option key={t}>{t}</option>)}</select></Field>
            </div>
            <Field label="Banner image (optional)" hint={bannerSrc ? "Used on the sign-up page, emails and social cards. Colours of the cards follow it." : "Fetched from your link when it has one. Or upload your own (wide image works best)."}>
              {bannerSrc ? (
                <div className="relative" data-testid="wz-banner">
                  <img src={bannerSrc} alt="Webinar banner" className="w-full max-h-40 object-cover rounded-lg" style={{ border: "1px solid var(--border)" }} onError={e => { e.currentTarget.style.display = "none"; }} />
                  <button type="button" onClick={clearBanner} className="absolute top-1.5 right-1.5 rounded-full p-1 bg-black/60 text-white" aria-label="Remove banner"><X size={12} /></button>
                </div>) : null}
              <label className="inline-block mt-1.5 text-xs font-semibold cursor-pointer" style={{ color: "#ea580c" }}>
                {bannerSrc ? "Replace image" : "Upload an image"}
                <input type="file" accept="image/*" className="hidden" data-testid="wz-banner-file" onChange={e => pickBanner(e.target.files?.[0])} />
              </label>
            </Field>
            <Field label="Join link" hint="Where people click to join live."><input className={inp} style={inpStyle} value={f.join_link} onChange={upd("join_link")} /></Field>
            <Field label="Speaker (optional)"><input className={inp} style={inpStyle} value={f.speaker} onChange={upd("speaker")} /></Field>
            <Field label="What will people learn? (optional)" hint="Blank is fine, we write it from the title."><textarea rows={2} className={inp} style={inpStyle} value={f.description} onChange={upd("description")} /></Field>
          </div>)}

        {step === 2 && (
          <div className="space-y-3">
            <p className="text-sm" style={{ color: "var(--text-secondary)" }}>Registrations come from people you invite. Add your list now, you can add more later.</p>
            <Field label="Paste emails (one per line, optional name before it)">
              <textarea rows={5} className={inp} style={inpStyle} value={pasted} onChange={e => setPasted(e.target.value)} placeholder={"Priya Sharma priya@acme.co\ntom@school.uk"} data-testid="wz-emails" />
            </Field>
            <div className="text-xs" style={{ color: "var(--text-muted)" }}>{emails.length ? `${emails.length} valid email${emails.length === 1 ? "" : "s"} found` : "Only people who agreed to hear from you. Every email has an unsubscribe link."}</div>
            {segs.length ? (
              <div>
                <div className="text-xs font-semibold mb-1.5" style={{ color: "var(--text-secondary)" }}>Or reuse people you already have</div>
                {segs.filter(s => ["past_attendees", "clicked_not_registered", "noshow_retarget", "invited_silent"].includes(s.key)).map(s => (
                  <label key={s.key} className="flex items-center gap-2 py-1 text-sm" style={{ color: "var(--text-primary)" }}>
                    <input type="checkbox" checked={!!pick[s.key]} onChange={e => setPick({ ...pick, [s.key]: e.target.checked })} />
                    {s.label} <span style={{ color: "var(--text-muted)" }}>({s.count})</span>
                  </label>))}
              </div>) : null}
          </div>)}

        {step === 3 && (
          <div className="space-y-3">
            {bannerSrc ? <img src={bannerSrc} alt="" className="w-full max-h-28 object-cover rounded-lg" onError={e => { e.currentTarget.style.display = "none"; }} /> : null}
            <div className="rounded-xl p-3 space-y-1.5" style={{ background: "var(--bg-surface)", border: "1px solid var(--border)" }} data-testid="wz-checks">
              {checks.map(([ok, text], i) => (
                <div key={i} className="flex gap-2 text-sm items-start" style={{ color: ok ? "var(--text-primary)" : "#B45309" }}>
                  <span className="mt-0.5">{ok ? <Check size={14} style={{ color: "#10B981" }} /> : <span>!</span>}</span><span>{text}</span>
                </div>))}
            </div>
            {!brandDone ? (
              <Field label="Your website (optional)" hint="We fetch your logo, colours and tone so emails look like you.">
                <input className={inp} style={inpStyle} value={site} onChange={e => setSite(e.target.value)} placeholder="yourcompany.com" data-testid="wz-site" />
              </Field>) : null}
            <div className="text-sm" style={{ color: "var(--text-secondary)" }}>
              ShowUp writes the confirmation, reminders (from a week before to 15 minutes before), the "we're live" note and the replay follow-up, on email and your connected social accounts.
            </div>
            <label className="flex items-start gap-2 text-sm" style={{ color: "var(--text-primary)" }}>
              <input type="checkbox" className="mt-1" checked={approve} onChange={e => setApprove(e.target.checked)} data-testid="wz-approve" />
              <span>Approve and schedule everything for me<span className="block text-xs" style={{ color: "var(--text-muted)" }}>Recommended. You can still edit or pause any message afterwards.</span></span>
            </label>
          </div>)}

        <div className="flex items-center justify-between mt-5">
          <button className="text-xs underline" style={{ color: "var(--text-muted)" }} onClick={() => { onClose(); onDetailed(); }} disabled={!!busy}>Use the detailed form</button>
          <div className="flex gap-2">
            {step > 1 ? <button className="px-3 py-2 rounded-lg text-sm" style={{ border: "1px solid var(--border)" }} onClick={() => setStep(step - 1)} disabled={!!busy}>Back</button> : null}
            {step < 3 ? (
              <button className="px-4 py-2 rounded-lg text-sm font-semibold text-white disabled:opacity-50" style={{ background: "#ea580c" }} disabled={step === 1 && !can1} onClick={() => setStep(step + 1)} data-testid="wz-next">Next</button>
            ) : (
              <button className="px-4 py-2 rounded-lg text-sm font-semibold text-white disabled:opacity-50" style={{ background: "#ea580c" }} disabled={!!busy} onClick={launch} data-testid="wz-launch">
                {busy || "Create webinar"}
              </button>)}
          </div>
        </div>
      </div>
    </div>
  );
}
