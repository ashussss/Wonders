// Public SEO pages: /use-cases, /use-cases/:slug, /integrations and /integrations/:slug.
// Content lives in src/lib/seoLandings.js, which scripts/prerender-blog.mjs also renders to static HTML for crawlers.
import { Link, useParams } from "react-router-dom";
import { Shell, Faq, Cta, usePageMeta } from "@/pages/Compare";
import ReminderKit from "@/components/ReminderKit";
import { USE_CASES, USE_CASES_INDEX, PLATFORMS, PLATFORMS_INDEX } from "@/lib/seoLandings";
import { COMPARE, pageTitle } from "@/lib/seoPages";

const H2 = ({ children }) => <h2 className="text-white text-2xl font-bold mt-10 mb-4">{children}</h2>;

function PlanTable({ rows }) {
  return (
    <div className="overflow-x-auto rounded-2xl border border-white/10 mb-6">
      <table className="w-full text-sm">
        <thead><tr className="bg-white/5"><th className="text-left p-3">When</th><th className="text-left p-3">Channel</th><th className="text-left p-3">What to send</th></tr></thead>
        <tbody>{rows.map(([when, ch, what]) => (
          <tr key={when + ch} className="border-t border-white/5"><td className="p-3 text-orange-300 whitespace-nowrap">{when}</td><td className="p-3 text-gray-300">{ch}</td><td className="p-3 text-gray-300">{what}</td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

function Examples({ items }) {
  return (
    <div className="space-y-3 mb-6">{items.map(([label, text]) => (
      <div key={label} className="rounded-xl border border-white/10 p-4">
        <div className="text-xs font-bold uppercase tracking-widest text-orange-500 mb-1">{label}</div>
        <p className="text-gray-300">{text}</p>
      </div>
    ))}</div>
  );
}

function Bullets({ items }) {
  return <ul className="list-disc pl-6 space-y-2 text-gray-300 mb-6">{items.map((b) => <li key={b}>{b}</li>)}</ul>;
}

function CardGrid({ entries, base }) {
  return (
    <div className="grid sm:grid-cols-2 gap-4">
      {entries.map(([k, v]) => (
        <Link key={k} to={`${base}/${k}`} className="rounded-2xl p-5 border border-white/10 hover:border-orange-500/50">
          <h2 className="text-white font-bold text-lg mb-1">{v.title}</h2><p className="text-gray-400 text-sm">{v.description}</p>
        </Link>
      ))}
    </div>
  );
}

function NotFound({ to, label }) {
  return <Shell><h1 className="text-white text-3xl font-bold mb-4">Page not found</h1><Link to={to} className="text-orange-500">{label}</Link></Shell>;
}

// ── /use-cases ───────────────────────────────────────────────────────────────
export function UseCaseIndex() {
  usePageMeta(pageTitle(USE_CASES_INDEX.title), USE_CASES_INDEX.description, "/use-cases");
  return (
    <Shell>
      <h1 className="text-white text-3xl md:text-5xl font-bold mb-6">{USE_CASES_INDEX.title}</h1>
      <p className="text-gray-300 mb-10">{USE_CASES_INDEX.intro}</p>
      <CardGrid entries={Object.entries(USE_CASES)} base="/use-cases" />
      <Cta />
    </Shell>
  );
}

export function UseCasePage() {
  const { slug } = useParams();
  const u = USE_CASES[slug];
  usePageMeta(u && pageTitle(u.title), u && u.description, `/use-cases/${slug}`);
  if (!u) return <NotFound to="/use-cases" label="See all use cases" />;
  return (
    <Shell>
      <p className="text-orange-500 text-sm font-bold uppercase tracking-widest mb-3">Webinar reminders for {u.audience}</p>
      <h1 className="text-white text-3xl md:text-5xl font-bold mb-6">{u.title}</h1>
      <p className="text-lg text-gray-300 mb-4 border-l-4 border-orange-600 pl-4"><strong className="text-white">Short answer:</strong> {u.answer}</p>
      <p className="text-gray-400 mb-6">{u.context}</p>
      <H2>Why {u.audience} lose registrants</H2>
      <div className="grid sm:grid-cols-2 gap-4 mb-6">{u.pains.map(([h, p]) => (
        <div key={h} className="rounded-2xl p-5 border border-white/10"><h3 className="text-white font-bold mb-2">{h}</h3><p className="text-gray-400">{p}</p></div>
      ))}</div>
      <H2>A reminder plan for {u.audience}</H2>
      <PlanTable rows={u.plan} />
      <H2>Messages you can copy</H2>
      <Examples items={u.examples} />
      <H2>Mistakes to avoid</H2>
      <Bullets items={u.mistakes} />
      <H2>What to measure</H2>
      <p className="text-gray-300 mb-4">{u.measure} Work out your own numbers with the <Link to="/tools/webinar-no-show-calculator" className="text-orange-400 underline">webinar no-show calculator</Link>.</p>
      <H2>How ShowUpAI does this for you</H2>
      <p className="text-gray-300 mb-4">{u.how}</p>
      <ReminderKit source={`use-case-${slug}`} placement="use-case" />
      <Faq items={u.faq} />
      <Cta />
      <H2>Related guides</H2>
      <div className="flex flex-wrap gap-3">
        {u.related.map((r) => USE_CASES[r] && <Link key={r} to={`/use-cases/${r}`} className="text-sm px-4 py-2 rounded-lg border border-white/10 text-gray-400 hover:text-white">{USE_CASES[r].name}</Link>)}
        <Link to="/webinar-attendance" className="text-sm px-4 py-2 rounded-lg border border-white/10 text-gray-400 hover:text-white">Complete attendance guide</Link>
        <Link to="/use-cases" className="text-sm px-4 py-2 rounded-lg border border-white/10 text-gray-400 hover:text-white">All use cases</Link>
      </div>
    </Shell>
  );
}

// ── /integrations ────────────────────────────────────────────────────────────
export function PlatformIndex() {
  usePageMeta(pageTitle(PLATFORMS_INDEX.title), PLATFORMS_INDEX.description, "/integrations");
  return (
    <Shell>
      <h1 className="text-white text-3xl md:text-5xl font-bold mb-6">{PLATFORMS_INDEX.title}</h1>
      <p className="text-gray-300 mb-10">{PLATFORMS_INDEX.intro}</p>
      <CardGrid entries={Object.entries(PLATFORMS)} base="/integrations" />
      <Cta />
    </Shell>
  );
}

export function PlatformPage() {
  const { slug } = useParams();
  const p = PLATFORMS[slug];
  usePageMeta(p && pageTitle(p.title), p && p.description, `/integrations/${slug}`);
  if (!p) return <NotFound to="/integrations" label="See all platforms" />;
  return (
    <Shell>
      <p className="text-orange-500 text-sm font-bold uppercase tracking-widest mb-3">{p.name} + ShowUpAI</p>
      <h1 className="text-white text-3xl md:text-5xl font-bold mb-6">{p.title}</h1>
      <p className="text-lg text-gray-300 mb-4 border-l-4 border-orange-600 pl-4"><strong className="text-white">Short answer:</strong> {p.answer}</p>
      <H2>What {p.name} sends on its own</H2>
      <Bullets items={p.native} />
      <p className="text-sm text-gray-500 mb-6">Source: <a href={p.sourceUrl} rel="noopener" className="underline">{p.name} help page</a>. Platforms change their settings, so check the current page for your plan.</p>
      <H2>Where it usually falls short</H2>
      <Bullets items={p.gaps} />
      <H2>A reminder plan for a {p.name} event</H2>
      <PlanTable rows={p.plan} />
      <H2>Messages you can copy</H2>
      <Examples items={p.examples} />
      <H2>Tips</H2>
      <Bullets items={p.tips} />
      <H2>How ShowUpAI works with {p.name}</H2>
      <p className="text-gray-300 mb-4">{p.how}</p>
      {p.compare && COMPARE[p.compare] && <p className="text-gray-300 mb-4">Full side by side: <Link to={`/compare/${p.compare}`} className="text-orange-400 underline">ShowUpAI vs {COMPARE[p.compare].name}</Link>.</p>}
      <ReminderKit source={`platform-${slug}`} placement="platform" competitor={p.name} />
      <Faq items={p.faq} />
      <Cta />
      <H2>Other platforms</H2>
      <div className="flex flex-wrap gap-3">
        {Object.entries(PLATFORMS).filter(([k]) => k !== slug).map(([k, v]) => <Link key={k} to={`/integrations/${k}`} className="text-sm px-4 py-2 rounded-lg border border-white/10 text-gray-400 hover:text-white">{v.name}</Link>)}
        <Link to="/integrations" className="text-sm px-4 py-2 rounded-lg border border-white/10 text-gray-400 hover:text-white">All platforms</Link>
      </div>
    </Shell>
  );
}
