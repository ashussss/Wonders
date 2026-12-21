import React, { useEffect } from "react";
import BlogHeader from "@/components/BlogHeader";
import { MarkdownBody } from "@/pages/BlogPost";
import { TERMS_MD, TERMS_UPDATED } from "@/lib/termsOfService";

export default function Terms() {
  useEffect(() => {
    document.title = "Terms of Service | ShowUpAI";
  }, []);

  return (
    <div className="max-w-2xl mx-auto p-6 text-[17px] leading-[1.75]">
      <BlogHeader />
      <h1 className="text-3xl font-bold tracking-tight mb-2" style={{ fontFamily: "Outfit" }}>Terms of Service</h1>
      <p className="text-sm text-gray-500 mb-6">
        Last updated <time dateTime={TERMS_UPDATED}>{TERMS_UPDATED}</time>
      </p>
      <MarkdownBody content={TERMS_MD} />
    </div>
  );
}
