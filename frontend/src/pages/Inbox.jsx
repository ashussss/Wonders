import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Loader2 } from "@/components/Icons";
import { api, fmtDate } from "@/lib/api";
import { toast } from "sonner";

// WhatsApp inbox: replies from contacts (Meta webhook) and your answers. Replies are free inside
// WhatsApp's 24-hour window after the contact's last message; outside it only an approved template works.

const card = { border: "1px solid var(--border)", background: "var(--bg-surface)", boxShadow: "var(--shadow-sm)" };
const errText = (e, d) => (typeof e?.response?.data?.detail === "string" ? e.response.data.detail : d);
const TICK = { sent: "✓", delivered: "✓✓", read: "✓✓", failed: "!" };

export default function Inbox() {
  const [threads, setThreads] = useState(null);
  const [setup, setSetup] = useState(null);
  const [phone, setPhone] = useState("");
  const [th, setTh] = useState(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);

  const loadList = useCallback(() => api.get("/inbox").then(r => setThreads(r.data.threads)).catch(() => setThreads([])), []);
  const open = useCallback((p) => { setPhone(p); api.get("/inbox/thread", { params: { phone: p } }).then(r => { setTh(r.data); loadList(); }).catch(e => toast.error(errText(e, "Couldn't open"))); }, [loadList]);
  useEffect(() => { loadList(); api.get("/inbox/setup").then(r => setSetup(r.data)).catch(() => {}); const t = setInterval(loadList, 30000); return () => clearInterval(t); }, [loadList]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [th]);

  const send = async (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    try { await api.post("/inbox/reply", { phone, body: text }); setText(""); open(phone); }
    catch (err) { toast.error(errText(err, "Couldn't send")); } finally { setBusy(false); }
  };

  return (
    <div className="space-y-4" data-testid="inbox-page">
      <div>
        <h1 className="text-2xl font-semibold" style={{ color: "var(--text-primary)" }}>Inbox</h1>
        <p className="text-sm" style={{ color: "var(--text-secondary)" }}>WhatsApp replies from your contacts. Answer inside 24 hours of their last message and it is free.</p>
      </div>
      {setup && !setup.configured ? (
        <div className="rounded-xl p-4 text-sm" style={card}>
          WhatsApp isn't connected yet. Add your own WhatsApp Cloud API number in <Link to="/app/settings" className="underline font-semibold">Settings</Link> and point Meta's webhook to ShowUp. Then replies show up here.
        </div>) : null}
      <div className="grid md:grid-cols-[320px_1fr] gap-4">
        <div className="rounded-2xl overflow-hidden" style={card} data-testid="inbox-threads">
          {!threads ? <div className="p-6 text-center"><Loader2 className="animate-spin inline" /></div>
            : threads.length === 0 ? <div className="p-6 text-sm text-center" style={{ color: "var(--text-muted)" }}>No conversations yet.</div>
            : threads.map(t => (
              <button key={t.phone} onClick={() => open(t.phone)} className="w-full text-left px-4 py-3 block"
                style={{ borderBottom: "1px solid var(--border)", background: phone === t.phone ? "rgba(234,88,12,.08)" : undefined }} data-testid="inbox-thread">
                <div className="flex justify-between gap-2">
                  <span className="font-medium text-sm truncate" style={{ color: "var(--text-primary)" }}>{t.name}</span>
                  {t.unread ? <span className="text-[11px] font-bold px-1.5 rounded-full text-white" style={{ background: "#ea580c" }}>{t.unread}</span> : null}
                </div>
                <div className="text-xs truncate" style={{ color: "var(--text-muted)" }}>{t.last_direction === "out" ? "You: " : ""}{t.last_body}</div>
              </button>))}
        </div>
        <div className="rounded-2xl flex flex-col min-h-[420px]" style={card} data-testid="inbox-conversation">
          {!th ? <div className="m-auto text-sm" style={{ color: "var(--text-muted)" }}>Pick a conversation</div> : (
            <>
              <div className="px-4 py-3" style={{ borderBottom: "1px solid var(--border)" }}>
                <div className="font-semibold" style={{ color: "var(--text-primary)" }}>{th.name}</div>
                <div className="text-xs" style={{ color: "var(--text-muted)" }}>+{th.phone}{th.email ? ` · ${th.email}` : ""}</div>
              </div>
              <div className="flex-1 overflow-auto p-4 space-y-2 max-h-[55vh]">
                {th.messages.map(m => (
                  <div key={m.id} className={`flex ${m.direction === "out" ? "justify-end" : "justify-start"}`}>
                    <div className="max-w-[80%] rounded-2xl px-3 py-2 text-sm whitespace-pre-wrap"
                      style={m.direction === "out" ? { background: "#ea580c", color: "#fff", opacity: m.automated ? .75 : 1 } : { background: "var(--bg-surface)", border: "1px solid var(--border)", color: "var(--text-primary)" }}>
                      {m.body}
                      <div className="text-[10px] mt-0.5 opacity-70">{fmtDate(m.at)}{m.direction === "out" ? ` ${TICK[m.status] || ""}` : ""}</div>
                    </div>
                  </div>))}
                <div ref={end} />
              </div>
              <form onSubmit={send} className="p-3" style={{ borderTop: "1px solid var(--border)" }}>
                {!th.window_open ? <div className="text-xs mb-2" style={{ color: "#B45309" }}>Their last message was over 24 hours ago. WhatsApp only allows your approved template now (set it in Settings), otherwise sending fails.</div> : null}
                <div className="flex gap-2">
                  <textarea rows={2} value={text} onChange={e => setText(e.target.value)} placeholder="Write a reply" data-testid="inbox-text"
                    className="flex-1 rounded-lg px-3 py-2 text-sm outline-none" style={{ border: "1px solid var(--border)", background: "var(--bg-base)", color: "var(--text-primary)" }} />
                  <button disabled={busy || !text.trim()} className="px-4 rounded-lg text-sm font-semibold text-white disabled:opacity-50" style={{ background: "#ea580c" }} data-testid="inbox-send">{busy ? "…" : "Send"}</button>
                </div>
              </form>
            </>)}
        </div>
      </div>
    </div>
  );
}
