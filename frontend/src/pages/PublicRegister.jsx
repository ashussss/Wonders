import { useEffect, useState } from "react";
import { CheckCircle2 } from "@/components/Icons";
import { useParams } from "react-router-dom";
import axios from "axios";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

function whenText(info) {
  if (!info?.starts_at) return "";
  try {
    const d = new Date(info.starts_at);
    const opts = { weekday: "long", day: "numeric", month: "long", hour: "numeric", minute: "2-digit",
                   timeZone: info.timezone || "UTC", timeZoneName: "short" };
    return d.toLocaleString("en-GB", opts);
  } catch { return ""; }
}

// The host's sign-up page: their banner, title and date, then name + email.
// If the host set an "after sign-up" page (their own event page), people are sent
// there once they're registered here, so the host keeps both lists.
export default function PublicRegister() {
  const { wid } = useParams();
  const [info, setInfo] = useState(null);
  const [form, setForm] = useState({ name: "", email: "", phone: "", whatsapp_consent: false, sms_consent: false, email_consent: true });
  const [done, setDone] = useState(false);
  const [nextUrl, setNextUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    axios.get(`${API}/webinars/${wid}/public`).then(r => setInfo(r.data)).catch(() => setInfo({}));
  }, [wid]);

  useEffect(() => {
    if (!done || !nextUrl) return undefined;
    const t = setTimeout(() => { window.location.href = nextUrl; }, 2500);
    return () => clearTimeout(t);
  }, [done, nextUrl]);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const r = await axios.post(`${API}/webinars/${wid}/register`, { ...form, source: "form" });
      setNextUrl(r.data?.next_url || info?.next_url || "");
      setDone(true);
    } catch (e) {
      setErr(e?.response?.data?.detail || "Failed to register");
    } finally { setBusy(false); }
  };

  // The host's brand when they have one, the original dark page when they don't.
  const th = info?.theme;
  const C = th
    ? { page: th.soft, card: th.bg, fg: th.fg, muted: th.muted, line: th.muted + "44", field: th.soft, accent: th.accent, onAccent: th.on_accent }
    : { page: "#000000", card: "#0A0A0A", fg: "#ffffff", muted: "#9CA3AF", line: "rgba(255,255,255,.1)", field: "rgba(255,255,255,.05)", accent: "#ffffff", onAccent: "#000000" };
  const btn = info?.button_color || C.accent;
  const btnText = info?.button_text_color || C.onAccent;
  const font = info?.font ? `'${info.font}', Outfit, sans-serif` : undefined;
  const when = whenText(info);
  const input = "w-full rounded-md px-3 py-2 focus:outline-none focus:ring-2";
  const inputStyle = { border: `1px solid ${C.line}`, background: C.field, color: C.fg };
  const label = "block text-xs font-semibold uppercase tracking-wider mb-1";
  const hasPhone = !!form.phone.trim();
  const shareUrl = typeof window !== "undefined" ? `${window.location.origin}/r/${wid}` : "";

  return (
    <div className="min-h-screen flex items-center justify-center p-4 sm:p-6" style={{ background: C.page, fontFamily: font }}>
      {info?.font && <link rel="stylesheet" href={`https://fonts.googleapis.com/css2?family=${encodeURIComponent(info.font)}:wght@400;600;700&display=swap`} />}
      <div className="rounded-xl shadow-lg max-w-md w-full overflow-hidden" style={{ background: C.card, border: `1px solid ${C.line}`, color: C.fg }}>
        {info?.has_banner && (
          <img src={`${API}/webinars/${wid}/banner.img`} alt="" className="w-full h-auto block" data-testid="pr-banner" />
        )}
        <div className="p-6 sm:p-8">
          {info?.logo_url ? <img src={info.logo_url} alt={info.brand_name || ""} className="h-9 w-auto mb-3" data-testid="pr-logo" />
            : (info?.brand_name && <div className="text-xs font-semibold uppercase tracking-wider mb-2" style={{ color: C.muted }}>{info.brand_name}</div>)}
          {info?.title && <h1 className="text-2xl font-bold mb-1" style={{ fontFamily: font || "Outfit", color: C.fg }} data-testid="pr-title">{info.title}</h1>}
          {when && <div className="text-sm mb-1" style={{ color: C.fg }}>{when}{info?.speaker ? ` · with ${info.speaker.split(",")[0]}` : ""}</div>}
          <div className="text-xs mb-6" style={{ color: C.muted }}>{info?.tagline ? `${info.tagline} · ` : ""}Free · Live online</div>
          {done ? (
            <div className="text-center py-4" data-testid="reg-success">
              <CheckCircle2 size={44} className="mx-auto mb-3" style={{ color: C.accent }} />
              <h2 className="text-xl font-bold mb-1" style={{ fontFamily: font || "Outfit", color: C.fg }}>You&apos;re in.</h2>
              <p className="text-sm" style={{ color: C.muted }}>Check your inbox: your confirmation and calendar invite are on the way.</p>
              <div data-testid="pr-share" className="mt-5 text-sm" style={{ color: C.muted }}>
                <div className="mb-2">Know someone who'd like this? Share it.</div>
                <div className="flex flex-wrap justify-center gap-2">
                  {[
                    ["WhatsApp", `https://wa.me/?text=${encodeURIComponent(`${info?.title || "Free live session"}: ${shareUrl}`)}`],
                    ["LinkedIn", `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(shareUrl)}`],
                    ["Email", `mailto:?subject=${encodeURIComponent(info?.title || "Free live session")}&body=${encodeURIComponent(shareUrl)}`],
                  ].map(([name, href]) => (
                    <a key={name} href={href} target="_blank" rel="noopener noreferrer" className="px-3 py-1.5 rounded-md text-xs font-semibold no-underline"
                      style={{ border: `1px solid ${C.line}`, color: C.fg }}>{name}</a>
                  ))}
                  <button type="button" className="px-3 py-1.5 rounded-md text-xs font-semibold" style={{ border: `1px solid ${C.line}`, color: C.fg }}
                    onClick={() => { try { navigator.clipboard.writeText(shareUrl); } catch (e2) { /* clipboard blocked */ } }}>Copy link</button>
                </div>
              </div>
              {nextUrl && (
                <a href={nextUrl} data-testid="pr-next" className="inline-block mt-5 px-5 py-2.5 rounded-md font-semibold"
                  style={{ background: btn, color: btnText }}>
                  One last step: confirm your seat on {info?.brand_name || "the event page"}
                </a>
              )}
            </div>
          ) : (
            <form onSubmit={submit} data-testid="public-reg-form" className="space-y-3">
              <div>
                <label className={label} style={{ color: C.muted }}>Name</label>
                <input data-testid="pr-name" required value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} className={input} style={inputStyle} />
              </div>
              <div>
                <label className={label} style={{ color: C.muted }}>Work email</label>
                <input data-testid="pr-email" type="email" required value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} className={input} style={inputStyle} />
              </div>
              <div>
                <label className={label} style={{ color: C.muted }}>Mobile number (optional)</label>
                <input data-testid="pr-phone" type="tel" inputMode="tel" autoComplete="tel" placeholder="+44 7700 900123"
                  value={form.phone} onChange={e => setForm({ ...form, phone: e.target.value, ...(e.target.value.trim() ? {} : { whatsapp_consent: false, sms_consent: false }) })} className={input} style={inputStyle} />
              </div>
              <fieldset className="space-y-1.5" data-testid="pr-consent">
                <legend className="text-xs font-semibold uppercase tracking-wider mb-1" style={{ color: C.muted }}>How can we remind you?</legend>
                <label className="flex items-start gap-2 text-xs" style={{ color: C.muted }}>
                  <input data-testid="pr-email-consent" type="checkbox" className="mt-0.5" checked={form.email_consent}
                    onChange={e => setForm({ ...form, email_consent: e.target.checked })} />
                  <span>Email me the joining link and reminders.</span>
                </label>
                <label className="flex items-start gap-2 text-xs" style={{ color: hasPhone ? C.muted : C.line }}>
                  <input data-testid="pr-whatsapp-consent" type="checkbox" className="mt-0.5" disabled={!hasPhone} checked={hasPhone && form.whatsapp_consent}
                    onChange={e => setForm({ ...form, whatsapp_consent: e.target.checked })} />
                  <span>WhatsApp me a reminder{hasPhone ? "" : " (add your mobile number first)"}.</span>
                </label>
                <label className="flex items-start gap-2 text-xs" style={{ color: hasPhone ? C.muted : C.line }}>
                  <input data-testid="pr-sms-consent" type="checkbox" className="mt-0.5" disabled={!hasPhone} checked={hasPhone && form.sms_consent}
                    onChange={e => setForm({ ...form, sms_consent: e.target.checked })} />
                  <span>Text me (SMS) a reminder and the join link. Reply STOP any time.</span>
                </label>
              </fieldset>
              {err && <div className="text-sm text-red-500">{err}</div>}
              <button data-testid="pr-submit" disabled={busy} className="w-full font-semibold py-2.5 rounded-md disabled:opacity-50"
                style={{ background: btn, color: btnText }}>
                {busy ? "Saving your seat…" : (info?.cta_label || "Save my free seat")}
              </button>
              <p data-testid="pr-privacy" className="text-[11px] leading-snug" style={{ color: C.muted }}>
                {info?.brand_name || "The host"} uses your details only to send you the joining link, reminders and
                follow-ups for this session, under UK GDPR. We never sell your data. Every email has an unsubscribe
                link, and you can ask us to delete your details at any time.
              </p>
            </form>
          )}
          <a href="https://showupai.live" target="_blank" rel="noopener noreferrer" data-testid="pr-powered"
            className="mt-6 flex items-center justify-center gap-1.5 text-[11px] no-underline" style={{ color: C.muted }}>
            <span>Powered by</span>
            <img src="/logo.png" alt="ShowUp AI" className="h-4 w-4 rounded" data-testid="pr-powered-logo" />
            <span className="underline font-semibold">showupai.live</span>
          </a>
        </div>
      </div>
    </div>
  );
}
