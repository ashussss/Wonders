import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { loadGis, getGoogleClientId } from "@/lib/google";

// Official "Sign in with Google" button. Hidden until a client ID is configured.
export default function GoogleSignIn({ next = "/app", text = "continue_with" }) {
  const ref = useRef(null);
  const [ready, setReady] = useState(false);
  const { setSession } = useAuth();
  const nav = useNavigate();

  useEffect(() => {
    let live = true;
    (async () => {
      const clientId = await getGoogleClientId();
      if (!clientId || !live) return;
      try { await loadGis(); } catch { return; }
      if (!live || !ref.current) return;
      window.google.accounts.id.initialize({
        client_id: clientId,
        ux_mode: "popup",
        callback: async ({ credential }) => {
          try {
            const r = await api.post("/auth/google", { credential });
            setSession(r.data.token, r.data.user);
            nav(next);
          } catch (e) {
            toast.error(e?.response?.data?.detail || "Google sign-in failed. Please try again.");
          }
        },
      });
      window.google.accounts.id.renderButton(ref.current, {
        theme: "filled_black", size: "large", shape: "pill", text, width: 320,
      });
      setReady(true);
    })();
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [next, text]);

  return (
    <div style={{ display: ready ? "block" : "none" }} data-testid="google-signin">
      <div ref={ref} className="flex justify-center" />
      <div className="flex items-center gap-3 my-5 text-[11px] uppercase tracking-widest text-white/40">
        <span className="h-px flex-1 bg-white/10" />or<span className="h-px flex-1 bg-white/10" />
      </div>
    </div>
  );
}
