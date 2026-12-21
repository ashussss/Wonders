// GA4 funnel events. gtag is loaded in public/index.html; when it is missing (ad blocker, tests) this does nothing.
export const PLAN_PRICES = { starter: 29, growth: 79, agency: 199 };

export function track(name, params = {}) {
  try { if (typeof window !== "undefined" && window.gtag) window.gtag("event", name, params); } catch { /* ignore */ }
}

const item = (plan) => ({ item_id: plan, item_name: `ShowUp AI ${plan}`, price: PLAN_PRICES[plan] || 0, quantity: 1 });

export const trackSignUp = (method = "email") => track("sign_up", { method });

export const trackBeginCheckout = (plan) =>
  track("begin_checkout", { currency: "USD", value: PLAN_PRICES[plan] || 0, items: [item(plan)] });

export const trackPurchase = (plan, transactionId) =>
  track("purchase", { currency: "USD", value: PLAN_PRICES[plan] || 0, transaction_id: transactionId || undefined, items: [item(plan)] });
