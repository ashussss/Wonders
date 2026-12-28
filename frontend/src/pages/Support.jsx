import React, { useEffect } from "react";
import BlogHeader from "@/components/BlogHeader";

export default function Support() {
  useEffect(() => {
    document.title = "Support | ShowUpAI";
  }, []);

  return (
    <div className="max-w-2xl mx-auto p-6 text-[17px] leading-[1.75]">
      <BlogHeader />
      <h1 className="text-3xl font-bold tracking-tight mb-4" style={{ fontFamily: "Outfit" }}>ShowUpAI Support</h1>
      <p>Need help with ShowUpAI? Email us at <a className="underline" href="mailto:hello@showupai.live">hello@showupai.live</a> and we will reply within one business day.</p>
      <h2 className="text-xl font-semibold mt-8 mb-2">Common questions</h2>
      <h3 className="font-semibold mt-4">How do I sign in?</h3>
      <p>Go to <a className="underline" href="/login">showupai.live/login</a> and choose "Sign in with Google", or use your email and password.</p>
      <h3 className="font-semibold mt-4">How do I export contacts to Google Sheets?</h3>
      <p>Open Contacts in the app and click "Export to Google Sheets". ShowUpAI only creates the file you export. It cannot see your other Drive files.</p>
      <h3 className="font-semibold mt-4">How do I add contacts to a webinar?</h3>
      <p>Open your webinar, then upload a CSV or add contacts by hand. You can review and approve every message before it sends.</p>
      <h3 className="font-semibold mt-4">How do I delete my data or account?</h3>
      <p>Email us from your account address and we will remove it. See our <a className="underline" href="/privacy">Privacy Policy</a> and <a className="underline" href="/terms">Terms of Service</a>.</p>
    </div>
  );
}
