// Prerender published blog posts into static HTML after `craco build`.
// Crawlers that don't run JavaScript (GPTBot, PerplexityBot, ClaudeBot, LinkedIn, X) then see the full article.
// Humans still get the React app: it mounts over this HTML on load.
// This script must never fail the build.
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { execSync } from "node:child_process";

const SITE = "https://showupai.live";
const API = (process.env.REACT_APP_BACKEND_URL || "https://showup-backend-2bfj.onrender.com") + "/api";
const BUILD = path.resolve(process.cwd(), "build");

const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

async function getJSON(url, tries = 4) {
  for (let i = 0; i < tries; i++) {
    try {
      const ctrl = new AbortController();
      const t = setTimeout(() => ctrl.abort(), 70000); // Render can take ~60s to wake up
      const r = await fetch(url, { signal: ctrl.signal });
      clearTimeout(t);
      if (r.ok) return await r.json();
      console.log(`[prerender] ${url} -> HTTP ${r.status}`);
    } catch (e) {
      console.log(`[prerender] ${url} attempt ${i + 1} failed: ${e.message}`);
    }
    await new Promise((res) => setTimeout(res, 5000));
  }
  return null;
}

// og:image / Article image: copy the cover from Render into the Netlify build, so link previews and Google Images
// don't depend on Render being awake. Falls back to the Render URL if the copy fails.
async function staticCover(slug) {
  const remote = `${API}/blog/${slug}/cover.png`;
  try {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), 30000);
    const r = await fetch(remote, { signal: ctrl.signal });
    clearTimeout(t);
    const type = r.headers.get("content-type") || "";
    if (!r.ok || !type.startsWith("image/")) throw new Error(`HTTP ${r.status} ${type}`);
    const dir = path.join(BUILD, "blog-covers");
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, `${slug}.png`), Buffer.from(await r.arrayBuffer()));
    return `${SITE}/blog-covers/${slug}.png`;
  } catch (e) {
    console.log(`[prerender] cover ${slug} not copied (${e.message}), using Render URL`);
    return remote;
  }
}

// src/lib/*.js is ESM source inside a CommonJS package; load it through a temp .mjs copy.
async function loadLib(name) {
  const src = fs.readFileSync(path.resolve(`src/lib/${name}.js`), "utf8");
  const tmp = path.join(os.tmpdir(), `${name}-${Date.now()}.mjs`);
  fs.writeFileSync(tmp, src);
  return import(tmp);
}
const loadMarkdown = () => loadLib("markdown");

function inlineHtml(md, text) {
  return md.splitInline(text).map((p) =>
    p.t === "b" ? `<strong>${esc(p.v)}</strong>`
    : p.t === "code" ? `<code>${esc(p.v)}</code>`
    : p.t === "a" ? `<a href="${esc(p.href)}" rel="noopener">${esc(p.v)}</a>`
    : esc(p.v)
  ).join("");
}

function bodyHtml(md, content) {
  return md.parseMarkdown(content).map((b, i) => {
    if (b.type === "h") return `<h${b.level} id="${esc(md.headingId(b.text))}">${esc(b.text)}</h${b.level}>`;
    if (b.type === "p" && i === 0) return `<div class="qa"><p><strong>Quick answer:</strong> ${inlineHtml(md, b.text)}</p></div>`;
    if (b.type === "p") return `<p>${inlineHtml(md, b.text)}</p>`;
    if (b.type === "quote") return `<blockquote class="qa"><p>${inlineHtml(md, b.text)}</p></blockquote>`;
    if (b.type === "code") return `<pre>${esc(b.text)}</pre>`;
    if (b.type === "table")
      return `<table><thead><tr>${b.head.map((c) => `<th>${inlineHtml(md, c)}</th>`).join("")}</tr></thead><tbody>${b.rows
        .map((r) => `<tr>${r.map((c) => `<td>${inlineHtml(md, c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const tag = b.type === "ol" ? "ol" : "ul";
    return `<${tag}>${b.items.map((it) => `<li>${inlineHtml(md, it.text)}${it.children.length ? `<ul>${it.children.map((c) => `<li>${inlineHtml(md, c)}</li>`).join("")}</ul>` : ""}</li>`).join("")}</${tag}>`;
  }).join("\n");
}

function setHead(shell, { title, description, url, image, type, jsonld, robots }) {
  let h = shell;
  const rep = (re, val) => { h = re.test(h) ? h.replace(re, val) : h.replace("</head>", `${val}\n</head>`); };
  rep(/<title>[\s\S]*?<\/title>/, `<title>${esc(title)}</title>`);
  rep(/<meta name="description"[^>]*>/, `<meta name="description" content="${esc(description)}" />`);
  rep(/<meta property="og:title"[^>]*>/, `<meta property="og:title" content="${esc(title)}" />`);
  rep(/<meta property="og:description"[^>]*>/, `<meta property="og:description" content="${esc(description)}" />`);
  rep(/<meta property="og:url"[^>]*>/, `<meta property="og:url" content="${esc(url)}" />`);
  rep(/<meta property="og:type"[^>]*>/, `<meta property="og:type" content="${type}" />`);
  rep(/<meta name="twitter:title"[^>]*>/, `<meta name="twitter:title" content="${esc(title)}" />`);
  rep(/<meta name="twitter:description"[^>]*>/, `<meta name="twitter:description" content="${esc(description)}" />`);
  if (image) {
    rep(/<meta property="og:image"[^>]*>/, `<meta property="og:image" content="${esc(image)}" />`);
    rep(/<meta name="twitter:image"[^>]*>/, `<meta name="twitter:image" content="${esc(image)}" />`);
  }
  rep(/<link rel="canonical"[^>]*>/, `<link rel="canonical" href="${esc(url)}" />`);
  if (robots) rep(/<meta name="robots"[^>]*>/, `<meta name="robots" content="${esc(robots)}" />`);
  if (jsonld) h = h.replace("</head>", `<script type="application/ld+json">${JSON.stringify(jsonld).replace(/</g, "\\u003c")}</script>\n</head>`);
  return h;
}

const STYLE = `<style>.pr{max-width:720px;margin:0 auto;padding:24px;font-family:system-ui,sans-serif;line-height:1.7;color:#111}
.pr img{max-width:100%;height:auto;border-radius:12px}.pr table{border-collapse:collapse;width:100%}.pr td,.pr th{border-bottom:1px solid #ddd;padding:6px;text-align:left}
.pr pre{white-space:pre-wrap;background:#f6f6f6;padding:12px;border-radius:8px}
.pr .qa{background:#f6f6f6;border-left:4px solid #EA580C;padding:4px 16px;border-radius:8px}</style>`;

// Same footer on every prerendered page: About/Privacy/contact links and the founder are trust signals for search and AI answers.
// Footer link block on every prerendered page: one crawlable path to every use-case, platform, tool and comparison page.
// Filled in by writeSeoPages once seoPages.js / seoLandings.js are loaded (blog posts are written after it runs).
let FOOTER_LINKS = "";
const SITE_FOOTER_TAIL = `<p>© ShowUpAI · <a href="/about">About</a> · <a href="/blog">Blog</a> · <a href="/webinar-attendance">Attendance guide</a> · <a href="/privacy">Privacy</a> · <a href="/terms">Terms</a></p>
<p>Built by <a href="/about">Ashutosh Kumar Singh</a>, B2B marketer with 13+ years in SEO, content, demand generation and events.</p>
<address>Contact: <a href="mailto:hello@showupai.live">hello@showupai.live</a></address>`;
const siteFooter = () => `<footer>${FOOTER_LINKS}${SITE_FOOTER_TAIL}</footer>`;

function withRoot(shell, html) {
  if (!html.includes("<footer")) html += siteFooter();
  return shell.replace(/<div id="root"><\/div>/, `<div id="root">${STYLE}<div class="pr">${html}</div></div>`);
}

// Last real change to the compare/tools copy (git date of seoPages.js), shown as dateModified on those pages.
function seoUpdated(fallback) {
  try {
    const d = execSync("git log -1 --format=%cs -- src/lib/seoPages.js", { cwd: path.join(path.dirname(new URL(import.meta.url).pathname), ".."), stdio: ["ignore", "pipe", "ignore"] }).toString().trim();
    if (/^\d{4}-\d{2}-\d{2}$/.test(d)) return d;
  } catch (e) { /* shallow or no git: use fallback */ }
  return fallback;
}

function graphFrom(shell) {
  const m = shell.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/);
  try { return JSON.parse(m[1])["@graph"] || []; } catch (e) { return []; }
}

function homeHtml(graph, posts) {
  const app = graph.find((n) => n["@type"] === "SoftwareApplication") || {};
  const faq = (graph.find((n) => n["@type"] === "FAQPage") || {}).mainEntity || [];
  const offers = ((app.offers || {}).offers) || [];
  return `<header><nav aria-label="Main"><a href="/">ShowUpAI</a> · <a href="/blog">Blog</a> · <a href="/webinar-attendance">Webinar attendance guide</a> · <a href="/tools">Free tools</a> · <a href="/compare">Compare</a> · <a href="/about">About</a> · <a href="/register">Start free trial</a></nav></header>
<main>
<h1>Make people actually show up for your webinar</h1>
<p class="hero-description">${esc(app.description || "")}</p>
<p><a href="/register">Start your 14-day free trial</a> (no card required)</p>
<h2>How ShowUpAI works</h2>
<ol><li>Add your webinar (paste the event URL or enter the details).</li><li>ShowUpAI builds an 11-touch send plan and writes the copy for every channel, in two variants.</li><li>You review, edit and approve. Nothing sends without approval.</li><li>Approved touches go out on schedule; see attendance by channel afterwards.</li></ol>
<h2>The 11-touch sequence</h2>
<ol><li>Registration confirmation + calendar invite (on registration)</li><li>Awareness post (21 days before)</li><li>Newsletter / insight (19 days before)</li><li>Engagement poll (14 days before)</li><li>Case study (10 days before)</li><li>Infographic teaser (8 days before)</li><li>Urgency message (5 days before)</li><li>Final warm-up (1 day before)</li><li>Join link (1 hour before)</li><li>Thank-you for attendees (after the event)</li><li>No-show follow-up (2 days after)</li></ol>
<h2>Features</h2>
<ul>${(app.featureList || []).map((f) => `<li>${esc(f)}</li>`).join("")}</ul>
<h2>Free webinar tools</h2>
<ul><li><a href="/tools/webinar-no-show-calculator">Webinar no-show calculator</a></li><li><a href="/tools/webinar-roi-calculator">Webinar ROI calculator</a></li><li><a href="/tools/webinar-title-generator">Webinar title generator</a></li></ul>
<h2>Compare ShowUpAI</h2>
<p><a href="/compare/zoom">vs Zoom Webinars</a> · <a href="/compare/demio">vs Demio</a> · <a href="/compare/livestorm">vs Livestorm</a> · <a href="/compare/webinarjam">vs WebinarJam</a> · <a href="/compare/on24">vs ON24</a> · <a href="/compare/gotowebinar">vs GoTo Webinar</a> · <a href="/compare/activecampaign">vs ActiveCampaign</a> · <a href="/compare/buffer">vs Buffer</a></p>
<h2>Pricing</h2>
<ul>${offers.map((o) => `<li><strong>${esc(o.name)}</strong>: $${esc(o.price)}/month. ${esc(o.description)}</li>`).join("")}</ul>
<h2>Frequently asked questions</h2>
${faq.map((q) => `<h3>${esc(q.name)}</h3><p>${esc((q.acceptedAnswer || {}).text || "")}</p>`).join("\n")}
${posts && posts.length ? `<h2>Latest from the blog</h2><ul>${posts.slice(0, 6).map((p) => `<li><a href="/blog/${esc(p.slug)}">${esc(p.title)}</a></li>`).join("")}</ul>` : ""}
</main>
${siteFooter()}`;
}

function aboutHtml() {
  return `<header><nav aria-label="Main"><a href="/">ShowUpAI</a> · <a href="/blog">Blog</a> · <a href="/about">About</a></nav></header>
<main><h1>About ShowUpAI</h1>
<p>ShowUpAI is webinar attendance software. It exists for one reason: to make the people who register for your webinar actually show up.</p>
<h2>What we do</h2><p>You add a webinar, and ShowUpAI writes, schedules and sends an 11-touch reminder sequence across email, LinkedIn, Facebook, Instagram, WhatsApp/SMS, Circle.so and calendar invites. It starts three weeks before the event with value-led touches, moves to urgency and the join link, and ends with separate follow-ups for attendees and no-shows. You approve every message before it goes out.</p>
<p>ShowUpAI works alongside whichever webinar platform you already use, including Zoom, Microsoft Teams, Google Meet, Livestorm, Circle.so events, Eventbrite and Luma.</p>
<h2>Why we built it</h2><p>Running webinars for B2B and education communities, we kept seeing a good topic, a good speaker, plenty of registrations and a mostly empty room. The difference was what happened between sign-up and start time. ShowUpAI automates that part.</p>
<h2>Who's behind it</h2><p>ShowUpAI is built by Ashutosh Kumar Singh, a B2B marketer with 13+ years across SEO, content, demand generation and events.</p>
<h2>Facts</h2><ul><li>Product: webinar attendance software (web app)</li><li>Website: <a href="https://showupai.live">showupai.live</a></li><li>Launched: 2026</li><li>Plans: Starter $29/month, Growth $79/month, Agency $199/month; 14-day free trial, no card required</li><li>Contact: <a href="mailto:hello@showupai.live">hello@showupai.live</a></li></ul>
<p><a href="/register">Increase my attendance</a> · <a href="/blog">Read the blog</a></p></main>`;
}

function waitlistHtml() {
  return `<header><nav aria-label="Main"><a href="/">ShowUpAI</a> · <a href="/blog">Blog</a> · <a href="/about">About</a> · <a href="/login">Sign in</a></nav></header>
<main><h1>Join the ShowUpAI waitlist</h1>
<p>Stop losing your registrants. ShowUpAI writes personalised reminder touches for every webinar across email, LinkedIn, WhatsApp, Instagram and more. You approve every message. They show up.</p>
<h2>What early access gets you</h2><ul><li>3 months free for early access members</li><li>AI-written reminder sequence for each webinar, from registration to no-show follow-up</li><li>Multi-channel sends: email, LinkedIn, Facebook, Instagram, WhatsApp/SMS, Circle.so and calendar invites</li><li>No credit card required</li></ul>
<h2>Who it's for</h2><p>Coaches and consultants, B2B SaaS companies, course creators, agencies, EdTech platforms, community managers and HR / L&amp;D teams who run webinars.</p>
<p>Questions? <a href="mailto:hello@showupai.live">hello@showupai.live</a> · <a href="/blog">Read the blog</a></p></main>`;
}

// Static sitemap: Googlebot often times out on the proxied Render sitemap while Render wakes up
// ("Temporary processing error"). Publishing triggers a Netlify build, so this stays current.
// If Render can't be reached, no file is written and /_redirects falls back to the live proxy.
async function writeSitemap() {
  for (let i = 0; i < 3; i++) {
    try {
      const ctrl = new AbortController();
      const t = setTimeout(() => ctrl.abort(), 70000);
      const r = await fetch(`${API}/sitemap.xml`, { signal: ctrl.signal });
      clearTimeout(t);
      const xml = r.ok ? await r.text() : "";
      if (xml.includes("<urlset")) {
        fs.writeFileSync(path.join(BUILD, "sitemap.xml"), xml);
        return console.log("[prerender] wrote static sitemap.xml");
      }
      console.log(`[prerender] sitemap -> HTTP ${r.status}`);
    } catch (e) {
      console.log(`[prerender] sitemap attempt ${i + 1} failed: ${e.message}`);
    }
    await new Promise((res) => setTimeout(res, 5000));
  }
  console.log("[prerender] no static sitemap, /sitemap.xml stays proxied to Render");
}

// Compare pages, free tools and the pillar guide (content in src/lib/seoPages.js, shared with the React pages)
const SEO_NAV = `<header><nav aria-label="Main"><a href="/">ShowUpAI</a> · <a href="/webinar-attendance">Webinar attendance guide</a> · <a href="/use-cases">Use cases</a> · <a href="/tools">Free tools</a> · <a href="/compare">Compare</a> · <a href="/blog">Blog</a> · <a href="/register">Start free trial</a></nav></header>`;
const faqLd = (items) => ({ "@type": "FAQPage", mainEntity: items.map(([q, a]) => ({ "@type": "Question", name: q, acceptedAnswer: { "@type": "Answer", text: a } })) });
const faqHtml = (items) => `<h2>Frequently asked questions</h2>${items.map(([q, a]) => `<h3>${esc(q)}</h3><p>${esc(a)}</p>`).join("")}`;
const crumbs = (items) => ({ "@type": "BreadcrumbList", itemListElement: items.map(([name, url], i) => ({ "@type": "ListItem", position: i + 1, name, item: url })) });

async function buildFooterLinks() {
  const S = await loadLib("seoPages");
  const L = await loadLib("seoLandings");
  const group = (h, entries, base, label, all, allLabel) =>
    `<div><h3>${esc(h)}</h3><ul>${entries.map(([k, v]) => `<li><a href="${base}/${k}">${esc(label(v))}</a></li>`).join("")}<li><a href="${all}">${esc(allLabel)}</a></li></ul></div>`;
  FOOTER_LINKS = `<nav aria-label="Site links">${[
    group("Use cases", Object.entries(L.USE_CASES), "/use-cases", (v) => v.name, "/use-cases", "All use cases"),
    group("Platforms", Object.entries(L.PLATFORMS), "/integrations", (v) => v.name, "/integrations", "All platforms"),
    group("Free tools", Object.entries(S.TOOLS), "/tools", (v) => v.name, "/tools", "All free tools"),
    group("Compare", Object.entries(S.COMPARE), "/compare", (v) => `vs ${v.name}`, "/compare", "All comparisons"),
  ].join("")}</nav>`;
}

async function writeSeoPages(shell, list) {
  const S = await loadLib("seoPages");
  const L = await loadLib("seoLandings");
  const md = await loadMarkdown();
  const out = (rel, head, html) => {
    const file = path.join(BUILD, rel);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, withRoot(setHead(shell, { image: `${SITE}/og-image.png`, type: "website", ...head }), html));
  };
  const cta = `<p><a href="/register">Start your 14-day free trial of ShowUpAI</a> (no card required)</p>`;
  const UPDATED = seoUpdated(S.BEST.updated);
  const updatedP = `<p>Updated <time datetime="${UPDATED}">${UPDATED}</time> · By <a href="/about">Ashutosh Kumar Singh</a></p>`;
  let n = 0;

  for (const [key, c] of Object.entries(S.COMPARE)) {
    const url = `${SITE}/compare/${key}`;
    const faq = S.compareFaq(c);
    const rows = S.COMPARE_ROWS.map(([k, label]) => `<tr><td>${esc(label)}</td><td>${esc(S.SHOWUP[k])}</td><td>${esc(c.them[k])}</td></tr>`).join("");
    const others = Object.entries(S.COMPARE).filter(([k]) => k !== key).map(([k, v]) => `<li><a href="/compare/${k}">ShowUpAI vs ${esc(v.name)}</a></li>`).join("");
    out(`compare/${key}.html`, {
      title: S.pageTitle(c.title), description: c.description, url,
      jsonld: { "@context": "https://schema.org", "@graph": [
        { "@type": "WebPage", "@id": `${url}#webpage`, url, name: c.title, description: c.description, dateModified: UPDATED,
          about: [{ "@id": `${SITE}/#software` }, { "@type": "SoftwareApplication", name: c.name }], isPartOf: { "@id": `${SITE}/#website` } },
        crumbs([["Compare", `${SITE}/compare`], [`ShowUpAI vs ${c.name}`, url]]), faqLd(faq)] },
    }, `${SEO_NAV}<main><article><h1>${esc(c.title)}</h1>${updatedP}
<div class="qa"><p><strong>Short answer:</strong> ${esc(c.name)} is a ${esc(c.kind)}. ShowUpAI is webinar attendance software that works alongside it. ${esc(c.together)}</p></div>
<p>${esc(c.intro)}</p>
<h2>ShowUpAI vs ${esc(c.name)} at a glance</h2>
<table><thead><tr><th>Feature</th><th>ShowUpAI</th><th>${esc(c.name)}</th></tr></thead><tbody>${rows}</tbody></table>
<h2>Choose ${esc(c.name)} if</h2><p>${esc(c.chooseThem)}</p>
<h2>Choose ShowUpAI if</h2><p>${esc(c.chooseUs)}</p>
${(c.betterAt || []).length ? `<h2>What ${esc(c.name)} does better than ShowUpAI</h2><ul>${c.betterAt.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>` : ""}
<h2>Using ${esc(c.name)} and ShowUpAI together</h2><p>${esc(c.together)}</p>
${faqHtml(faq)}
<p>Read next: <a href="/webinar-attendance">How to increase webinar attendance</a> · <a href="/tools/webinar-no-show-calculator">Webinar no-show calculator</a></p>
${cta}<h2>Other comparisons</h2><ul>${others}</ul></article></main>`);
    n++;
  }
  out("compare.html", { title: S.pageTitle(S.COMPARE_INDEX.title), description: S.COMPARE_INDEX.description, url: `${SITE}/compare`,
    jsonld: { "@context": "https://schema.org", "@type": "CollectionPage", url: `${SITE}/compare`, name: S.COMPARE_INDEX.title, dateModified: UPDATED,
      hasPart: Object.entries(S.COMPARE).map(([k, v]) => ({ "@type": "WebPage", name: `ShowUpAI vs ${v.name}`, url: `${SITE}/compare/${k}` })) } },
    `${SEO_NAV}<main><h1>${esc(S.COMPARE_INDEX.title)}</h1>${updatedP}<p>ShowUpAI doesn't host webinars. It works alongside your webinar platform and handles what happens between registration and start time.</p>
<p>Comparing several tools at once? See <a href="/${S.BEST.slug}">the best webinar reminder software, compared</a>.</p>
<ul>${Object.entries(S.COMPARE).map(([k, v]) => `<li><a href="/compare/${k}">ShowUpAI vs ${esc(v.name)}</a>: ${esc(v.description)}</li>`).join("")}</ul>${cta}</main>`);

  // /best-webinar-reminder-software: list page built from the same compare data
  {
    const B = S.BEST;
    const burl = `${SITE}/${B.slug}`;
    const entries = [["ShowUpAI", "webinar attendance software", S.SHOWUP,
      "you already have a webinar platform and want more registrants to join, with reminders on several channels and your approval on every message.", null, SITE]]
      .concat(Object.entries(S.COMPARE).map(([k, c]) => [c.name, c.kind, c.them, c.chooseThem, c.intro, `${SITE}/compare/${k}`]));
    const keys = ["channels", "sequence", "copy", "noshow", "price"];
    const label = Object.fromEntries(S.COMPARE_ROWS);
    const items = entries.map(([name, kind, rows, best, intro, link], i) => `<h3>${i + 1}. ${esc(name)}</h3>
<p><strong>${esc(name)}</strong> is a ${esc(kind)}.${intro ? ` ${esc(intro)}` : ""}</p>
<ul>${keys.map((k) => `<li><strong>${esc(label[k])}:</strong> ${esc(rows[k])}</li>`).join("")}</ul>
<p><strong>Pick it if</strong> ${esc(best)}</p>
${i ? `<p><a href="${esc(link)}">ShowUpAI vs ${esc(name)}: full comparison</a></p>` : `<p><a href="/register">Try ShowUpAI free for 14 days</a></p>`}`).join("\n");
    const table = `<table><thead><tr><th>Tool</th><th>Type</th><th>Reminder channels</th><th>Who writes reminders</th></tr></thead><tbody>${entries.map(([name, kind, rows]) =>
      `<tr><td>${esc(name)}</td><td>${esc(kind)}</td><td>${esc(rows.channels)}</td><td>${esc(rows.copy)}</td></tr>`).join("")}</tbody></table>`;
    out(`${B.slug}.html`, {
      title: B.seoTitle, description: B.description, url: burl,
      jsonld: { "@context": "https://schema.org", "@graph": [
        { "@type": "Article", "@id": `${burl}#article`, headline: B.title, description: B.description, url: burl,
          datePublished: "2026-11-18", dateModified: B.updated, author: { "@type": "Person", name: "Ashutosh Kumar Singh", url: `${SITE}/about` }, publisher: { "@id": `${SITE}/#organization` } },
        { "@type": "ItemList", name: B.title, itemListElement: entries.map(([name, , , , , link], i) => ({
          "@type": "ListItem", position: i + 1, name, url: link })) },
        crumbs([["Compare", `${SITE}/compare`], [B.title, burl]]), faqLd(B.faq)] },
    }, `${SEO_NAV}<main><article><h1>${esc(B.title)}</h1><p>Updated <time datetime="${B.updated}">${B.updated}</time></p>
<div class="qa"><p><strong>Short answer:</strong> ${esc(B.answer)}</p></div>
<p><em>${esc(B.disclosure)}</em></p>
<h2>The ${entries.length} tools at a glance</h2>${table}
<h2>How we compared them</h2><ul>${B.howWeCompared.map((h) => `<li>${esc(h)}</li>`).join("")}</ul>
<h2>The tools</h2>
${items}
${faqHtml(B.faq)}
<p>Read next: <a href="/webinar-attendance">How to increase webinar attendance</a> · <a href="/tools/webinar-no-show-calculator">Webinar no-show calculator</a></p>${cta}</article></main>`);
    n++;
  }

  // /use-cases/<slug> and /integrations/<slug> (content in src/lib/seoLandings.js)
  const planHtml = (rows) => `<table><thead><tr><th>When</th><th>Channel</th><th>What to send</th></tr></thead><tbody>${rows.map(([w, c, t]) => `<tr><td>${esc(w)}</td><td>${esc(c)}</td><td>${esc(t)}</td></tr>`).join("")}</tbody></table>`;
  const exHtml = (items) => `<ul>${items.map(([l, t]) => `<li><strong>${esc(l)}:</strong> ${esc(t)}</li>`).join("")}</ul>`;
  const ulHtml = (items) => `<ul>${items.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>`;
  const pageLd = (url, title, description, trail, faq) => ({ "@context": "https://schema.org", "@graph": [
    { "@type": "WebPage", "@id": `${url}#webpage`, url, name: title, description, dateModified: UPDATED, about: { "@id": `${SITE}/#software` }, isPartOf: { "@id": `${SITE}/#website` } },
    crumbs(trail), faqLd(faq)] });
  for (const [key, u] of Object.entries(L.USE_CASES)) {
    const url = `${SITE}/use-cases/${key}`;
    out(`use-cases/${key}.html`, { title: S.pageTitle(u.title), description: u.description, url,
      jsonld: pageLd(url, u.title, u.description, [["Use cases", `${SITE}/use-cases`], [u.name, url]], u.faq) },
`${SEO_NAV}<main><article><h1>${esc(u.title)}</h1>${updatedP}
<div class="qa"><p><strong>Short answer:</strong> ${esc(u.answer)}</p></div>
<p>${esc(u.context)}</p>
<h2>Why ${esc(u.audience)} lose registrants</h2>${u.pains.map(([h, p]) => `<h3>${esc(h)}</h3><p>${esc(p)}</p>`).join("")}
<h2>A reminder plan for ${esc(u.audience)}</h2>${planHtml(u.plan)}
<h2>Messages you can copy</h2>${exHtml(u.examples)}
<h2>Mistakes to avoid</h2>${ulHtml(u.mistakes)}
<h2>What to measure</h2><p>${esc(u.measure)} Work out your own numbers with the <a href="/tools/webinar-no-show-calculator">webinar no-show calculator</a>.</p>
<h2>How ShowUpAI does this for you</h2><p>${esc(u.how)}</p>
${faqHtml(u.faq)}${cta}
<h2>Related guides</h2><ul>${u.related.filter((r) => L.USE_CASES[r]).map((r) => `<li><a href="/use-cases/${r}">${esc(L.USE_CASES[r].title)}</a></li>`).join("")}<li><a href="/webinar-attendance">How to increase webinar attendance</a></li><li><a href="/use-cases">All use cases</a></li></ul></article></main>`);
    n++;
  }
  out("use-cases.html", { title: S.pageTitle(L.USE_CASES_INDEX.title), description: L.USE_CASES_INDEX.description, url: `${SITE}/use-cases`,
    jsonld: { "@context": "https://schema.org", "@type": "CollectionPage", url: `${SITE}/use-cases`, name: L.USE_CASES_INDEX.title, dateModified: UPDATED,
      hasPart: Object.entries(L.USE_CASES).map(([k, v]) => ({ "@type": "WebPage", name: v.title, url: `${SITE}/use-cases/${k}` })) } },
    `${SEO_NAV}<main><h1>${esc(L.USE_CASES_INDEX.title)}</h1>${updatedP}<p>${esc(L.USE_CASES_INDEX.intro)}</p>
<ul>${Object.entries(L.USE_CASES).map(([k, v]) => `<li><a href="/use-cases/${k}">${esc(v.title)}</a>: ${esc(v.description)}</li>`).join("")}</ul>${cta}</main>`);
  for (const [key, p] of Object.entries(L.PLATFORMS)) {
    const url = `${SITE}/integrations/${key}`;
    out(`integrations/${key}.html`, { title: S.pageTitle(p.title), description: p.description, url,
      jsonld: pageLd(url, p.title, p.description, [["Platforms", `${SITE}/integrations`], [p.name, url]], p.faq) },
`${SEO_NAV}<main><article><h1>${esc(p.title)}</h1>${updatedP}
<div class="qa"><p><strong>Short answer:</strong> ${esc(p.answer)}</p></div>
<h2>What ${esc(p.name)} sends on its own</h2>${ulHtml(p.native)}<p>Source: <a href="${esc(p.sourceUrl)}" rel="noopener">${esc(p.name)} help page</a>. Platforms change their settings, so check the current page for your plan.</p>
<h2>Where it usually falls short</h2>${ulHtml(p.gaps)}
<h2>A reminder plan for a ${esc(p.name)} event</h2>${planHtml(p.plan)}
<h2>Messages you can copy</h2>${exHtml(p.examples)}
<h2>Tips</h2>${ulHtml(p.tips)}
<h2>How ShowUpAI works with ${esc(p.name)}</h2><p>${esc(p.how)}</p>
${p.compare && S.COMPARE[p.compare] ? `<p>Full side by side: <a href="/compare/${p.compare}">ShowUpAI vs ${esc(S.COMPARE[p.compare].name)}</a>.</p>` : ""}
${faqHtml(p.faq)}${cta}
<h2>Other platforms</h2><ul>${Object.entries(L.PLATFORMS).filter(([k]) => k !== key).map(([k, v]) => `<li><a href="/integrations/${k}">${esc(v.title)}</a></li>`).join("")}<li><a href="/integrations">All platforms</a></li></ul></article></main>`);
    n++;
  }
  out("integrations.html", { title: S.pageTitle(L.PLATFORMS_INDEX.title), description: L.PLATFORMS_INDEX.description, url: `${SITE}/integrations`,
    jsonld: { "@context": "https://schema.org", "@type": "CollectionPage", url: `${SITE}/integrations`, name: L.PLATFORMS_INDEX.title, dateModified: UPDATED,
      hasPart: Object.entries(L.PLATFORMS).map(([k, v]) => ({ "@type": "WebPage", name: v.title, url: `${SITE}/integrations/${k}` })) } },
    `${SEO_NAV}<main><h1>${esc(L.PLATFORMS_INDEX.title)}</h1>${updatedP}<p>${esc(L.PLATFORMS_INDEX.intro)}</p>
<ul>${Object.entries(L.PLATFORMS).map(([k, v]) => `<li><a href="/integrations/${k}">${esc(v.title)}</a>: ${esc(v.description)}</li>`).join("")}</ul>${cta}</main>`);

  // llms-full.txt: the guide, the list page, every comparison and tool in plain markdown for AI assistants
  {
    const B = S.BEST;
    const lines = [`# ShowUpAI: webinar attendance guide, comparisons and free tools`, "",
      `> Plain-text copy of the main pages on ${SITE} for AI assistants. ShowUpAI is webinar attendance software: an AI-written 11-touch reminder sequence across email, LinkedIn, Facebook, Instagram, WhatsApp/SMS, Circle.so and calendar invites, approved by the host before sending. It works alongside any webinar platform.`, "",
      `## ${S.GUIDE.title}`, `Source: ${SITE}/${S.GUIDE.slug} (updated ${S.GUIDE.updated})`, "", S.GUIDE.markdown.trim(), "",
      ...S.GUIDE.faq.flatMap(([q, a]) => [`### ${q}`, a, ""]),
      `## ${B.title}`, `Source: ${SITE}/${B.slug} (updated ${B.updated})`, "", B.answer, "", B.disclosure, "",
      ...[["ShowUpAI", "webinar attendance software", S.SHOWUP]].concat(Object.values(S.COMPARE).map((c) => [c.name, c.kind, c.them]))
        .map(([name, kind, r]) => `- **${name}** (${kind}). Reminder channels: ${r.channels}. Reminders written by: ${r.copy}. No-show follow-up: ${r.noshow}.`), "",
      ...Object.entries(S.COMPARE).flatMap(([k, c]) => [`## ShowUpAI vs ${c.name}`, `Source: ${SITE}/compare/${k}`, "",
        `${c.name} is a ${c.kind}. ShowUpAI is webinar attendance software that works alongside it. ${c.together}`, "", c.intro, "",
        `Choose ${c.name} if ${c.chooseThem}`, `Choose ShowUpAI if ${c.chooseUs}`, "",
        ...S.compareFaq(c).flatMap(([q, a]) => [`### ${q}`, a, ""])]),
      ...Object.entries(L.USE_CASES).flatMap(([k, u]) => [`## ${u.title}`, `Source: ${SITE}/use-cases/${k}`, "", u.answer, "", ...u.plan.map(([w, c, t]) => `- ${w} (${c}): ${t}`), "", ...u.faq.flatMap(([q, a]) => [`### ${q}`, a, ""])]),
      ...Object.entries(L.PLATFORMS).flatMap(([k, p]) => [`## ${p.title}`, `Source: ${SITE}/integrations/${k}`, "", p.answer, "", ...p.faq.flatMap(([q, a]) => [`### ${q}`, a, ""])]),
      ...Object.entries(S.TOOLS).flatMap(([k, t]) => [`## ${t.name} (free)`, `Source: ${SITE}/tools/${k}`, "", t.intro, "",
        ...t.how.map((h) => `- ${h}`), "", ...t.faq.flatMap(([q, a]) => [`### ${q}`, a, ""])]),
    ];
    fs.writeFileSync(path.join(BUILD, "llms-full.txt"), lines.join("\n"));
  }

  for (const [key, t] of Object.entries(S.TOOLS)) {
    const url = `${SITE}/tools/${key}`;
    const others = Object.entries(S.TOOLS).filter(([k]) => k !== key).map(([k, v]) => `<li><a href="/tools/${k}">${esc(v.name)}</a></li>`).join("");
    out(`tools/${key}.html`, {
      title: S.pageTitle(t.title), description: t.description, url,
      jsonld: { "@context": "https://schema.org", "@graph": [
        { "@type": "WebApplication", "@id": `${url}#app`, name: t.name, url, description: t.description, applicationCategory: "BusinessApplication",
          operatingSystem: "Web", isAccessibleForFree: true, dateModified: UPDATED, offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
          publisher: { "@id": `${SITE}/#organization` } },
        crumbs([["Free tools", `${SITE}/tools`], [t.name, url]]), faqLd(t.faq)] },
    }, `${SEO_NAV}<main><article><h1>${esc(t.title)}</h1>${updatedP}<div class="qa"><p>${esc(t.intro)}</p></div>
<p>The interactive tool loads in your browser. Free, no sign-up. You can also embed it on your own website: copy the embed code on this page.</p>
${key !== "webinar-title-generator" ? `<h2>Free 11-touch attendance plan</h2><p>After the calculation, enter your webinar date to get a dated reminder plan (what to send, on which channel, and when) and a calendar file (.ics) with every touch.</p><ol>${S.PLAN_TOUCHES.map((t) => `<li><strong>${esc(t.title)}</strong> (${esc(t.channel)}): ${esc(t.tip)}</li>`).join("")}</ol>` : ""}
<h2>How it works</h2><ul>${t.how.map((h) => `<li>${esc(h)}</li>`).join("")}</ul>
${key === "webinar-no-show-calculator" ? `<h2>Published attendance benchmarks</h2><ul>${S.BENCHMARKS.map((b) => `<li>${esc(b.source)} (${b.year}): ${b.rate}%, ${esc(b.note)}</li>`).join("")}</ul>` : ""}
${faqHtml(t.faq)}
<p>Read next: <a href="/webinar-attendance">How to increase webinar attendance</a></p>${cta}
<h2>More free tools</h2><ul>${others}</ul></article></main>`);
    // /embed/<tool>: bare widget for iframes on other sites. noindex, canonical to the full tool page.
    fs.mkdirSync(path.join(BUILD, "embed"), { recursive: true });
    fs.writeFileSync(path.join(BUILD, "embed", `${key}.html`), setHead(shell, {
      title: `${t.name} | ShowUpAI`, description: t.description, url, type: "website", robots: "noindex, follow" }));
    n++;
  }
  out("tools.html", { title: S.pageTitle(S.TOOLS_INDEX.title), description: S.TOOLS_INDEX.description, url: `${SITE}/tools`,
    jsonld: { "@context": "https://schema.org", "@type": "CollectionPage", url: `${SITE}/tools`, name: "Free webinar tools", dateModified: UPDATED,
      hasPart: Object.entries(S.TOOLS).map(([k, v]) => ({ "@type": "WebApplication", name: v.name, url: `${SITE}/tools/${k}` })) } },
    `${SEO_NAV}<main><h1>Free webinar tools</h1>${updatedP}<p>${esc(S.TOOLS_INDEX.description)}</p>
<ul>${Object.entries(S.TOOLS).map(([k, v]) => `<li><a href="/tools/${k}">${esc(v.name)}</a>: ${esc(v.description)}</li>`).join("")}</ul>
${(S.TOOLS_INDEX.sections || []).map((x) => `<h2>${esc(x.h)}</h2><p>${esc(x.p)}</p>`).join("")}${cta}</main>`);

  const G = S.GUIDE;
  const gurl = `${SITE}/${G.slug}`;
  const cluster = (Array.isArray(list) ? list : []).filter((p) => G.clusterWords.some((w) => (p.slug || "").includes(w))).slice(0, 20);
  const toc = md.tocFrom(G.markdown);
  out(`${G.slug}.html`, {
    title: G.seoTitle, description: G.description, url: gurl, type: "article",
    jsonld: { "@context": "https://schema.org", "@graph": [
      { "@type": "Article", headline: G.title, description: G.description, url: gurl, mainEntityOfPage: gurl, image: `${SITE}/og-image.png`,
        datePublished: "2026-11-04", dateModified: G.updated, author: { "@type": "Person", name: "Ashutosh Kumar Singh", url: `${SITE}/about` },
        publisher: { "@id": `${SITE}/#organization` } },
      crumbs([["Webinar attendance guide", gurl]]), faqLd(G.faq)] },
  }, `${SEO_NAV}<main><article><h1>${esc(G.title)}</h1><p>By Ashutosh Kumar Singh · Updated <time datetime="${G.updated}">${G.updated}</time></p>
<div class="qa"><p><strong>Quick answer:</strong> ${esc(G.faq[0][1])}</p></div>
${toc.length >= 3 ? `<nav aria-label="Table of contents"><p><strong>In this guide</strong></p><ol>${toc.map((t) => `<li><a href="#${esc(t.id)}">${esc(t.text)}</a></li>`).join("")}</ol></nav>` : ""}
${bodyHtml(md, G.markdown)}
${faqHtml(G.faq)}
${cluster.length ? `<h2>More on webinar attendance</h2><ul>${cluster.map((p) => `<li><a href="/blog/${esc(p.slug)}">${esc(p.title)}</a></li>`).join("")}</ul>` : ""}
${cta}</article></main>`);
  n++;
  console.log(`[prerender] wrote ${n} compare/tool/guide pages + indexes`);
}

async function main() {
  const shellPath = path.join(BUILD, "index.html");
  const cleanPath = path.join(BUILD, "app-shell.html");
  if (!fs.existsSync(shellPath)) return console.log("[prerender] no build/index.html, skipping");
  // Re-runs start from the clean shell saved by the first run
  const shell = fs.readFileSync(fs.existsSync(cleanPath) ? cleanPath : shellPath, "utf8");
  if (!shell.includes('<div id="root"></div>')) return console.log("[prerender] root div not found, skipping");
  // Clean shell kept for re-runs (setHead needs its canonical/og:url tags to replace)
  fs.writeFileSync(path.join(BUILD, "app-shell.html"), shell);
  // SPA fallback for every non-prerendered route (/_redirects: /* -> /spa.html). No homepage canonical or
  // og:url: a post published after the last Netlify build was served this file with canonical "/", so Google
  // folded it into the homepage. React (BlogPost.jsx) sets the right canonical once it renders.
  const spa = shell.replace(/\s*<link rel="canonical"[^>]*>/, "").replace(/\s*<meta property="og:url"[^>]*>/, "");
  // /blog/* not yet prerendered (post published after the last build) stays indexable; React sets its canonical.
  fs.writeFileSync(path.join(BUILD, "spa-blog.html"), spa);
  // Every other unknown URL (typos, old links, app routes) is a soft 404: keep it out of the index.
  fs.writeFileSync(path.join(BUILD, "spa.html"), spa.replace(/<meta name="robots"[^>]*>/, '<meta name="robots" content="noindex, follow" />'));

  const list = await getJSON(`${API}/blog`);
  await writeSitemap();
  await buildFooterLinks();
  const graph = graphFrom(shell);

  // Homepage + About: static, crawler-readable HTML (React mounts over it for humans)
  // Hide the static copy from JS-enabled browsers (the dark landing page renders over it) to avoid a flash;
  // crawlers without JavaScript still read the full text in the HTML.
  const homeShell = shell.replace("</head>", `<script>document.documentElement.classList.add("js")</script><style>html.js #root > .pr, html.js #root > style{display:none}</style>\n</head>`);
  fs.writeFileSync(shellPath, withRoot(homeShell, homeHtml(graph, Array.isArray(list) ? list.filter((p) => !p.noindex) : [])));
  const aboutPage = withRoot(setHead(shell, {
    title: "About ShowUpAI — Webinar Attendance Software",
    description: "ShowUpAI is webinar attendance software built to make registrants actually show up. What it does, why it exists, who builds it, and the facts.",
    url: `${SITE}/about`, image: `${SITE}/og-image.png`, type: "website",
    jsonld: { "@context": "https://schema.org", "@type": "AboutPage", "@id": `${SITE}/about#webpage`, url: `${SITE}/about`,
      name: "About ShowUpAI", about: { "@id": `${SITE}/#organization` }, isPartOf: { "@id": `${SITE}/#website` } },
  }), aboutHtml());
  // Flat files (about.html, blog.html, blog/<slug>.html), not <dir>/index.html: Netlify 301s /x to /x/ for a
  // directory index, which fights the no-slash canonical + sitemap URLs and makes Google report "Redirect error".
  fs.writeFileSync(path.join(BUILD, "about.html"), aboutPage);

  // Waitlist: the main signup landing page, indexed and in the sitemap. Without this file it is served the
  // app shell, whose canonical points at the homepage, so Google treats /waitlist as a duplicate of /.
  fs.writeFileSync(path.join(BUILD, "waitlist.html"), withRoot(setHead(homeShell, {
    title: "Join the ShowUpAI Waitlist — Early Access, 3 Months Free",
    description: "Get early access to ShowUpAI, the AI that makes webinar registrants actually show up. Early access members get 3 months free. No credit card.",
    url: `${SITE}/waitlist`, image: `${SITE}/og-image.png`, type: "website",
    jsonld: { "@context": "https://schema.org", "@type": "WebPage", "@id": `${SITE}/waitlist#webpage`, url: `${SITE}/waitlist`,
      name: "Join the ShowUpAI waitlist", about: { "@id": `${SITE}/#organization` }, isPartOf: { "@id": `${SITE}/#website` } },
  }), waitlistHtml()));

  // Privacy policy: same text as the /privacy React page (src/lib/privacyPolicy.js), indexed and in the sitemap.
  try {
    const md = await loadMarkdown();
    const { PRIVACY_MD, PRIVACY_UPDATED } = await loadLib("privacyPolicy");
    fs.writeFileSync(path.join(BUILD, "privacy.html"), withRoot(setHead(shell, {
      title: "Privacy Policy | ShowUpAI",
      description: "How ShowUpAI collects, uses, shares and protects personal data on showupai.live, and your rights under the GDPR.",
      url: `${SITE}/privacy`, image: `${SITE}/og-image.png`, type: "website",
      jsonld: { "@context": "https://schema.org", "@type": "WebPage", "@id": `${SITE}/privacy#webpage`, url: `${SITE}/privacy`,
        name: "ShowUpAI Privacy Policy", dateModified: PRIVACY_UPDATED, about: { "@id": `${SITE}/#organization` }, isPartOf: { "@id": `${SITE}/#website` } },
    }), `<header><nav aria-label="Main"><a href="/">ShowUpAI</a> · <a href="/blog">Blog</a> · <a href="/about">About</a></nav></header>
<main><h1>Privacy Policy</h1><p>Last updated <time datetime="${PRIVACY_UPDATED}">${PRIVACY_UPDATED}</time></p>
${bodyHtml(md, PRIVACY_MD)}</main>`));
  } catch (e) {
    console.log("[prerender] privacy page skipped:", e.message);
  }

  // Terms of service: same text as the /terms React page (src/lib/termsOfService.js).
  try {
    const md = await loadMarkdown();
    const { TERMS_MD, TERMS_UPDATED } = await loadLib("termsOfService");
    fs.writeFileSync(path.join(BUILD, "terms.html"), withRoot(setHead(shell, {
      title: "Terms of Service | ShowUpAI",
      description: "The terms for using ShowUpAI, the webinar attendance software at showupai.live.",
      url: `${SITE}/terms`, image: `${SITE}/og-image.png`, type: "website",
      jsonld: { "@context": "https://schema.org", "@type": "WebPage", "@id": `${SITE}/terms#webpage`, url: `${SITE}/terms`,
        name: "ShowUpAI Terms of Service", dateModified: TERMS_UPDATED, about: { "@id": `${SITE}/#organization` }, isPartOf: { "@id": `${SITE}/#website` } },
    }), `<header><nav aria-label="Main"><a href="/">ShowUpAI</a> · <a href="/blog">Blog</a> · <a href="/about">About</a></nav></header>
<main><h1>Terms of Service</h1><p>Last updated <time datetime="${TERMS_UPDATED}">${TERMS_UPDATED}</time></p>
${bodyHtml(md, TERMS_MD)}</main>`));
  } catch (e) {
    console.log("[prerender] terms page skipped:", e.message);
  }

  // Support page for the Google Workspace Marketplace listing.
  try {
    fs.writeFileSync(path.join(BUILD, "support.html"), withRoot(setHead(shell, {
      title: "Support | ShowUpAI",
      description: "Get help with ShowUpAI, the webinar attendance software at showupai.live.",
      url: `${SITE}/support`, image: `${SITE}/og-image.png`, type: "website",
      jsonld: { "@context": "https://schema.org", "@type": "ContactPage", "@id": `${SITE}/support#webpage`, url: `${SITE}/support`,
        name: "ShowUpAI Support", about: { "@id": `${SITE}/#organization` }, isPartOf: { "@id": `${SITE}/#website` } },
    }), `<header><nav aria-label="Main"><a href="/">ShowUpAI</a> · <a href="/blog">Blog</a> · <a href="/about">About</a></nav></header>
<main><h1>ShowUpAI Support</h1><p>Need help? Email <a href="mailto:hello@showupai.live">hello@showupai.live</a> and we reply within one business day.</p>
<p>See also the <a href="/privacy">Privacy Policy</a> and <a href="/terms">Terms of Service</a>.</p></main>`));
  } catch (e) {
    console.log("[prerender] support page skipped:", e.message);
  }

  // Login and register: account forms with no search value (and /register competes with /waitlist).
  // noindex keeps them out of Google; follow lets link equity pass. Self canonical instead of the homepage.
  const authPages = [
    ["login", "Sign in | ShowUpAI", "Sign in to your ShowUpAI account."],
    ["register", "Create your account | ShowUpAI", "Create a ShowUpAI account and start your free trial."],
  ];
  for (const [slug, title, description] of authPages) {
    fs.writeFileSync(path.join(BUILD, `${slug}.html`), setHead(shell, {
      title, description, url: `${SITE}/${slug}`, type: "website", robots: "noindex, follow",
    }));
  }
  console.log("[prerender] wrote homepage + about + waitlist + privacy + login + register + app-shell + spa");

  try {
    await writeSeoPages(shell, list);
  } catch (e) {
    console.log("[prerender] compare/tools/guide pages skipped:", e.message);
  }

  // A build without blog HTML would serve the empty app shell (spa.html) for /blog and every post, which crawlers
  // read as a 3-word page. Fail the build instead, so Netlify keeps the last good deploy live.
  if (!Array.isArray(list)) throw new BuildFailure("could not load the post list from the API");
  const md = await loadMarkdown();
  const posts = [];
  const missed = [];
  for (const item of list) {
    const p = await getJSON(`${API}/blog/${encodeURIComponent(item.slug)}`, 4);
    if (p && p.slug) posts.push(p); else missed.push(item.slug);
  }
  if (missed.length) console.log(`[prerender] could not load ${missed.length} post(s): ${missed.join(", ")}`);
  if (missed.length > Math.max(3, list.length * 0.05)) throw new BuildFailure(`${missed.length} of ${list.length} posts failed to load`);

  const nav = `<header><nav aria-label="Main"><a href="/">ShowUpAI</a> · <a href="/blog">Blog</a> · <a href="/webinar-attendance">Webinar attendance guide</a> · <a href="/tools">Free tools</a> · <a href="/compare">Compare</a> · <a href="/about">About</a></nav></header>`;
  // Off-topic posts stay reachable but carry noindex and are left out of the index, RSS, llms.txt and related links,
  // so Google spends its crawl on the posts that match what the site is about.
  const indexed = posts.filter((p) => !p.noindex);
  for (const p of posts) {
    const url = `${SITE}/blog/${p.slug}`;
    const image = await staticCover(p.slug);
    const desc = p.seo_description || p.meta_description || p.excerpt || "";
    const faqs = (p.faq_items || []).filter((f) => f.question && f.answer);
    const related = md.relatedPosts(p, indexed, 3);
    const person = p.author && p.author !== "ShowUpAI Team";
    const graph = [
      {
        "@type": "Article", headline: p.title, description: desc, image, url,
        datePublished: p.published_at, dateModified: p.updated_at || p.published_at,
        author: person ? { "@type": "Person", name: p.author, description: p.author_bio, ...(p.author_url ? { url: p.author_url } : {}) }
                       : { "@type": "Organization", name: "ShowUpAI" },
        publisher: { "@id": `${SITE}/#organization` },
        mainEntityOfPage: url, inLanguage: "en",
        ...(Array.isArray(p.tags) && p.tags.length ? { keywords: p.tags.join(", ") } : {}),
        ...(Array.isArray(p.entities) && p.entities.length ? { about: p.entities.slice(0, 8).map((e) => ({ "@type": "Thing", name: String(e) })) } : {}),
        ...((p.sources || []).length ? { citation: p.sources.map((x) => ({ "@type": "CreativeWork", name: x.source, url: x.url })) } : {}),
        speakable: { "@type": "SpeakableSpecification", cssSelector: [".qa", "h1"] },
      },
      { "@type": "BreadcrumbList", itemListElement: [
        { "@type": "ListItem", position: 1, name: "Blog", item: `${SITE}/blog` },
        { "@type": "ListItem", position: 2, name: p.title, item: url } ] },
    ];
    if (faqs.length) graph.push({ "@type": "FAQPage", mainEntity: faqs.map((f) => ({
      "@type": "Question", name: f.question, acceptedAnswer: { "@type": "Answer", text: f.answer } })) });

    const html = `${nav}<article><h1>${esc(p.title)}</h1>
<p>${person ? `By ${esc(p.author)} · ` : ""}Published <time datetime="${esc(p.published_at || "")}">${esc((p.published_at || "").slice(0, 10))}</time>${p.updated_at && (p.updated_at || "").slice(0, 10) !== (p.published_at || "").slice(0, 10) ? ` · Updated <time datetime="${esc(p.updated_at)}">${esc(p.updated_at.slice(0, 10))}</time>` : ""} · ${p.reading_time || 5} min read</p>
<img src="${esc(image)}" alt="${esc(p.title)}" width="1200" height="630" />
${(() => { const toc = md.tocFrom(p.content || ""); return toc.length >= 3 ? `<nav aria-label="Table of contents"><p><strong>In this article</strong></p><ol>${toc.map((t) => `<li><a href="#${esc(t.id)}">${esc(t.text)}</a></li>`).join("")}</ol></nav>` : ""; })()}
${bodyHtml(md, p.content || "")}
${faqs.length ? `<h2>Frequently asked questions</h2>${faqs.map((f) => `<h3>${esc(f.question)}</h3><p>${esc(f.answer)}</p>`).join("")}` : ""}
${person ? `<aside><p><strong>Written by ${esc(p.author)}</strong></p><p>${esc(p.author_bio || "")}</p></aside>` : ""}
${(p.sources || []).length ? `<p><strong>Sources:</strong> ${p.sources.map((s) => `<a href="${esc(s.url)}" rel="noopener">${esc(s.source)}</a>`).join(", ")}</p>` : ""}
${related.length ? `<h2>Related articles</h2><ul>${related.map((r) => `<li><a href="/blog/${esc(r.slug)}">${esc(r.title)}</a></li>`).join("")}</ul>` : ""}
<p>Free tools: <a href="/tools/webinar-no-show-calculator">no-show calculator</a> · <a href="/tools/webinar-roi-calculator">ROI calculator</a> · <a href="/tools/webinar-title-generator">title generator</a>. Full guide: <a href="/webinar-attendance">how to increase webinar attendance</a>.</p>
<p>Compare: <a href="/best-webinar-reminder-software">best webinar reminder software</a> · ${[["zoom", "Zoom"], ["demio", "Demio"], ["livestorm", "Livestorm"], ["webinarjam", "WebinarJam"], ["on24", "ON24"], ["gotowebinar", "GoTo Webinar"]].map(([k, n]) => `<a href="/compare/${k}">ShowUpAI vs ${n}</a>`).join(" · ")}.</p>
<p><a href="/register">Try ShowUpAI free</a></p></article>`;

    const page = withRoot(setHead(shell, { title: p.seo_title || `${p.title} | ShowUpAI`, description: desc, url, image, type: "article", jsonld: { "@context": "https://schema.org", "@graph": graph },
      ...(p.noindex ? { robots: "noindex, follow" } : {}) }), html);
    fs.mkdirSync(path.join(BUILD, "blog"), { recursive: true });
    fs.writeFileSync(path.join(BUILD, "blog", `${p.slug}.html`), page);
  }

  const listHtml = `${nav}<h1>ShowUpAI Blog</h1><p>Insights on webinars, attendance, and growing your audience.</p>
<ul>${indexed.map((p) => `<li><a href="/blog/${esc(p.slug)}">${esc(p.title)}</a><p>${esc(p.excerpt || "")}</p></li>`).join("")}</ul>`;
  const listPage = withRoot(setHead(shell, { title: "Blog | ShowUpAI — Webinar Attendance Insights",
    description: "Practical guides on webinar attendance, reminder sequences and no-show reduction from ShowUpAI.",
    url: `${SITE}/blog`, type: "website",
    jsonld: { "@context": "https://schema.org", "@type": "Blog", name: "ShowUpAI Blog", url: `${SITE}/blog`,
      blogPost: indexed.map((p) => ({ "@type": "BlogPosting", headline: p.title, url: `${SITE}/blog/${p.slug}`, datePublished: p.published_at })) } }), listHtml);
  fs.writeFileSync(path.join(BUILD, "blog.html"), listPage);
  // RSS feed
  const rfc = (d) => { try { return new Date(d).toUTCString(); } catch (e) { return ""; } };
  const rss = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>
<title>ShowUpAI Blog</title><link>${SITE}/blog</link>
<description>Practical, number-backed guides on webinar attendance, reminders and no-shows.</description>
<language>en</language><atom:link href="${SITE}/rss.xml" rel="self" type="application/rss+xml" />
${indexed.map((p) => `<item><title>${esc(p.title)}</title><link>${SITE}/blog/${esc(p.slug)}</link><guid>${SITE}/blog/${esc(p.slug)}</guid>${p.published_at ? `<pubDate>${rfc(p.published_at)}</pubDate>` : ""}<description>${esc(p.excerpt || p.meta_description || "")}</description>${p.author ? `<author>hello@showupai.live (${esc(p.author)})</author>` : ""}</item>`).join("\n")}
</channel></rss>`;
  fs.writeFileSync(path.join(BUILD, "rss.xml"), rss);

  // llms.txt: append a list of articles so AI assistants can find them
  const llmsPath = path.join(BUILD, "llms.txt");
  if (fs.existsSync(llmsPath) && indexed.length) {
    const base = fs.readFileSync(llmsPath, "utf8").trimEnd();
    const block = `\n\n## Blog articles\n\n${indexed.map((p) => `- [${p.title}](${SITE}/blog/${p.slug}): ${(p.excerpt || p.meta_description || "").replace(/\s+/g, " ")}`).join("\n")}\n`;
    fs.writeFileSync(llmsPath, base + block);
  }
  console.log(`[prerender] wrote ${posts.length} post pages + blog index + rss.xml + llms.txt list`);
}

class BuildFailure extends Error {}

main()
  .then(() => process.exit(0))
  .catch((e) => {
    if (e instanceof BuildFailure) {
      console.log("[prerender] FAILING BUILD:", e.message);
      process.exit(1);
    }
    console.log("[prerender] error (ignored):", e.message);
    process.exit(0);
  });
