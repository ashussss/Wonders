import React, { useMemo, useState } from "react";
import { Link } from "react-router-dom";

// Inline "what is one attendee worth" calculator shown under every blog post.
// Example defaults; readers change them to their own numbers.
const money = (n) =>
  "$" + (Math.round(n) >= 1000 ? Math.round(n).toLocaleString("en-US") : (Math.round(n * 100) / 100).toLocaleString("en-US"));

function Field({ label, value, onChange, suffix, prefix, step = 1 }) {
  return (
    <label className="block text-xs font-medium">
      <span className="text-muted-foreground">{label}</span>
      <span className="mt-1 flex items-center rounded-lg border bg-white px-3 py-2 focus-within:ring-2 focus-within:ring-orange-500">
        {prefix && <span className="text-muted-foreground mr-1">{prefix}</span>}
        <input
          type="number"
          inputMode="decimal"
          min="0"
          step={step}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="w-full bg-transparent text-sm text-black outline-none"
        />
        {suffix && <span className="text-muted-foreground ml-1">{suffix}</span>}
      </span>
    </label>
  );
}

export default function RevenueMath({ source = "" }) {
  const [reg, setReg] = useState("300");
  const [show, setShow] = useState("40");
  const [conv, setConv] = useState("2.5");
  const [deal, setDeal] = useState("12000");

  const r = useMemo(() => {
    const n = (v) => Math.max(0, parseFloat(v) || 0);
    const R = n(reg), S = Math.min(100, n(show)) / 100, C = Math.min(100, n(conv)) / 100, D = n(deal);
    const attendees = R * S;
    const perAttendee = C * D;
    const revenue = attendees * perAttendee;
    const noShows = R - attendees;
    const plus10 = Math.min(1, S + 0.1);
    const gain = (R * plus10 - attendees) * perAttendee;
    return { attendees, perAttendee, revenue, noShows, lost: noShows * perAttendee, gain, perRegistrant: R ? revenue / R : 0 };
  }, [reg, show, conv, deal]);

  return (
    <section className="my-10 rounded-2xl border-2 border-orange-200 bg-orange-50/60 p-5 md:p-6 text-black" aria-labelledby="revenue-math-h">
      <p className="text-[11px] font-bold uppercase tracking-[0.2em] text-orange-600 mb-1">Revenue math</p>
      <h2 id="revenue-math-h" className="text-xl font-bold mb-1" style={{ fontFamily: "Outfit" }}>
        What is one attendee worth to you?
      </h2>
      <p className="text-sm text-black/70 mb-4">
        Revenue = registrants x show-up rate x attendee-to-customer rate x deal value. The numbers below are an example: change them to yours.
      </p>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-5">
        <Field label="Registrants" value={reg} onChange={setReg} />
        <Field label="Show-up rate" value={show} onChange={setShow} suffix="%" />
        <Field label="Attendees who buy" value={conv} onChange={setConv} suffix="%" step={0.1} />
        <Field label="Deal value" value={deal} onChange={setDeal} prefix="$" step={100} />
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-center">
        <div className="rounded-xl bg-white p-3 border">
          <p className="text-[11px] text-black/60">One attendee is worth</p>
          <p className="text-lg font-bold">{money(r.perAttendee)}</p>
        </div>
        <div className="rounded-xl bg-white p-3 border">
          <p className="text-[11px] text-black/60">Webinar revenue</p>
          <p className="text-lg font-bold">{money(r.revenue)}</p>
        </div>
        <div className="rounded-xl bg-white p-3 border">
          <p className="text-[11px] text-black/60">Left with {Math.round(r.noShows)} no-shows (upper bound)</p>
          <p className="text-lg font-bold text-red-600">{money(r.lost)}</p>
        </div>
        <div className="rounded-xl bg-white p-3 border border-orange-300">
          <p className="text-[11px] text-black/60">+10 points of show-up adds</p>
          <p className="text-lg font-bold text-orange-600">{money(r.gain)}</p>
        </div>
      </div>

      <div className="mt-4 flex flex-col sm:flex-row gap-3">
        <Link
          to={`/register?utm_source=blog&utm_medium=revenue_math&utm_content=${encodeURIComponent(source)}`}
          className="flex-1 text-center px-5 py-2.5 rounded-full bg-orange-600 hover:bg-orange-500 text-white text-sm font-semibold"
        >
          Raise my show-up rate free for 14 days
        </Link>
        <Link to="/tools/webinar-roi-calculator" className="flex-1 text-center px-5 py-2.5 rounded-full border bg-white text-sm font-semibold hover:bg-black/5">
          Full ROI calculator
        </Link>
      </div>
      <p className="mt-2 text-[11px] text-black/50">
        Revenue per registrant: {money(r.perRegistrant)}. No-shows are often less engaged than attendees, so treat the lost figure as the most you could recover.
      </p>
    </section>
  );
}
