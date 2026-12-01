import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { listDeputes, loadSnapshot, type Snapshot } from "./lib/db";
import type { DeputeSummary } from "./lib/types";
import TrustBanner from "./components/TrustBanner";
import Explorer from "./pages/Explorer";
import ProfileDetail from "./pages/ProfileDetail";
import ReferenceSmic from "./pages/ReferenceSmic";

interface Ctx {
  snapshot: Snapshot;
  deputes: DeputeSummary[];
}
const SnapshotContext = createContext<Ctx | null>(null);
export function useSnapshot(): Ctx {
  const c = useContext(SnapshotContext);
  if (!c) throw new Error("Snapshot non chargé");
  return c;
}

/** Routage par fragment (#/…) : fonctionne en statique (Cloudflare Pages) et dans Tauri sans configuration serveur. */
function useHashRoute(): string {
  const [hash, setHash] = useState(() => window.location.hash || "#/");
  useEffect(() => {
    const on = () => { setHash(window.location.hash || "#/"); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

export type Theme = "light" | "dark";
function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      const t = localStorage.getItem("ottp-theme");
      if (t === "light" || t === "dark") return t;
    } catch { /* stockage indisponible */ }
    return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  });
  const [hc, setHc] = useState<boolean>(() => {
    try { return localStorage.getItem("ottp-hc") === "1"; } catch { return false; }
  });
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.classList.toggle("hc", hc);
    try { localStorage.setItem("ottp-theme", theme); localStorage.setItem("ottp-hc", hc ? "1" : "0"); } catch { /* ignore */ }
  }, [theme, hc]);
  return { theme, setTheme, hc, setHc };
}

export default function App() {
  const [state, setState] = useState<{ ctx?: Ctx; error?: string }>({});
  const route = useHashRoute();
  const themeCtl = useTheme();

  useEffect(() => {
    loadSnapshot()
      .then((snapshot) => setState({ ctx: { snapshot, deputes: listDeputes(snapshot) } }))
      .catch((e: Error) => setState({ error: e.message }));
  }, []);

  const page = useMemo(() => {
    if (route.startsWith("#/reference/smic")) return <ReferenceSmic />;
    const m = route.match(/^#\/(?:depute|personne)\/(.+)$/);
    if (m) return <ProfileDetail id={decodeURIComponent(m[1])} />;
    return <Explorer />;
  }, [route]);

  if (state.error) {
    return (
      <main className="mx-auto max-w-xl p-6">
        <div className="card p-5 border-warn">
          <h1 className="text-lg font-semibold">Snapshot indisponible</h1>
          <p className="mt-2 text-sm text-muted">{state.error}</p>
          <p className="mt-2 text-sm text-muted">Aucune donnée n'est affichée tant que l'intégrité de la base n'est pas vérifiée.</p>
        </div>
      </main>
    );
  }
  if (!state.ctx) {
    return (
      <main className="flex min-h-screen items-center justify-center p-6" aria-busy="true">
        <p className="text-sm text-muted">Chargement et vérification SHA-256 du snapshot local…</p>
      </main>
    );
  }
  return (
    <SnapshotContext.Provider value={state.ctx}>
      <TrustBanner {...themeCtl} />
      <main className="mx-auto max-w-6xl px-4 pb-16 pt-4 sm:px-6">{page}</main>
      <footer className="mx-auto max-w-6xl px-4 pb-8 text-xs text-muted sm:px-6">
        OTTP — données exclusivement issues de l'Open Data public (AN, RNE, HATVP, DILA, INSEE). Aucune donnée n'est
        envoyée à un serveur : la base est lue localement dans votre {state.ctx.snapshot.mode === "desktop" ? "application" : "navigateur"}.
      </footer>
    </SnapshotContext.Provider>
  );
}
