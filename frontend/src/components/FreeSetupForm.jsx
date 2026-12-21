import { useState } from "react";
import { api } from "@/lib/api";
import { track } from "@/lib/track";
import { Check, ArrowRight } from "@/components/Icons";

/**
 * "We'll set up your next webinar for you, free." Sends POST /api/leads/setup-request.
 * The hidden "website" field is a honeypot for bots.
 */
export default function FreeSetupForm({ page = "home" }) {
  const [f, setF] = useState({ name: "", email: "", webinar: "", when: "", website: "" });
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await api.post("/leads/setup-request", { ...f, page });
      track("generate_lead", { lead_source: `setup-request:${page}` });
      setDone(true);
    } catch (err) {
      setError(err?.response?.data?.detail || "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  if (done) {
    return (
      <div className="rounded-2xl p-8 text-center" data-testid="setup-request-done"
        style={{ background: "rgba(234,88,12,0.08)", border: "1px solid rgba(234,88,12,0.4)" }}>
        <Check size={28} className="text-orange-500 mx-auto mb-3" />
        <p className="text-white text-lg font-semibold mb-1">Got it. We'll be in touch within one working day.</p>
        <p className="text-gray-300 text-sm">We'll reply by email with your reminder sequence ready for you to approve.</p>
      </div>
    );
  }

  const input = "w-full rounded-xl bg-white/[0.04] border border-white/[0.12] px-4 py-3 text-white placeholder-gray-500 focus:outline-none focus:border-orange-500";
  return (
    <form onSubmit={submit} className="grid sm:grid-cols-2 gap-3 text-left" data-testid="setup-request-form">
      <input className={input} placeholder="Your name" value={f.name} onChange={set("name")} required data-testid="setup-name" />
      <input className={input} type="email" placeholder="Work email" value={f.email} onChange={set("email")} required data-testid="setup-email" />
      <input className={`${input} sm:col-span-2`} placeholder="Webinar link or title" value={f.webinar} onChange={set("webinar")} required data-testid="setup-webinar" />
      <input className={`${input} sm:col-span-2`} placeholder="When is it? (e.g. 14 Jan, 4 pm GMT)" value={f.when} onChange={set("when")} data-testid="setup-when" />
      <input type="text" name="website" tabIndex={-1} autoComplete="off" value={f.website} onChange={set("website")}
        className="hidden" aria-hidden="true" />
      {error && <p className="sm:col-span-2 text-sm text-red-400">{error}</p>}
      <button type="submit" disabled={busy} data-testid="setup-submit"
        className="sm:col-span-2 inline-flex items-center justify-center gap-2 bg-orange-600 hover:bg-orange-500 disabled:opacity-60 text-white font-semibold px-6 py-3 rounded-xl transition-all">
        {busy ? "Sending..." : <>Set up my webinar free <ArrowRight size={16} /></>}
      </button>
    </form>
  );
}
