import { forwardRef, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { toPng } from "html-to-image";
import QRCode from "qrcode";
import { useSnapshot } from "../App";
import { dateFr, eur, pct, snapshotDate } from "../lib/format";
import { moyensAnnuels, parlEnVigueur, presidenceDeSeance } from "../lib/calc";
import type { Profile } from "../lib/types";

/**
 * Carte de synthèse « vérifiée » générée 100 % côté client (aucun envoi réseau).
 * Elle ne contient que des faits de la Vue A, l'horodatage et l'empreinte du snapshot, et des QR codes
 * vers les fiches officielles AN et HATVP.
 */
export default function VerifiedCardExport({ profile }: { profile: Profile }) {
  const { snapshot } = useSnapshot();
  const ref = useRef<HTMLDivElement>(null);
  const [qr, setQr] = useState<{ an: string; hatvp: string | null } | null>(null);
  const [etat, setEtat] = useState<"idle" | "busy" | "done" | "error">("idle");

  const exporter = async () => {
    setEtat("busy");
    try {
      const d = profile.summary;
      const opts = { margin: 1, width: 220, errorCorrectionLevel: "M" as const, color: { dark: "#111827", light: "#ffffff" } };
      const an = await QRCode.toDataURL(d.urlAN, opts);
      const hatvp = d.urlHatvp ? await QRCode.toDataURL(d.urlHatvp, opts) : null;
      setQr({ an, hatvp });
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      if (!ref.current) throw new Error("carte non rendue");
      const png = await toPng(ref.current, { pixelRatio: 2, cacheBust: true, backgroundColor: "#ffffff" });
      const a = document.createElement("a");
      a.href = png;
      a.download = `OTTP_${d.nom}_${d.prenom}_${snapshot.manifest.version}.png`.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^A-Za-z0-9_.-]/g, "_");
      document.body.appendChild(a); a.click(); a.remove();
      (window as unknown as { __ottpLastExport?: string }).__ottpLastExport = png; // inspection en test
      setEtat("done");
    } catch (e) {
      console.error(e);
      setEtat("error");
    } finally {
      setTimeout(() => setQr(null), 0);
    }
  };

  return (
    <>
      <div className="flex flex-wrap gap-2 no-print">
        <button className="btn-primary" onClick={exporter} disabled={etat === "busy"} aria-live="polite">
          {etat === "busy" ? "Génération…" : "Exporter la Fiche Vérifiée (PNG + QR Codes)"}
        </button>
        <button className="btn" onClick={() => window.print()} title="Enregistrer en PDF via la boîte d'impression">PDF</button>
      </div>
      {etat === "done" && <span className="text-xs text-ok" role="status">Carte PNG générée localement.</span>}
      {etat === "error" && <span className="text-xs text-warn" role="status">Échec de la génération de l'image.</span>}
      {qr && createPortal(<Carte ref={ref} profile={profile} qr={qr} />, document.body)}
    </>
  );
}

const Carte = forwardRef<HTMLDivElement, { profile: Profile; qr: { an: string; hatvp: string | null } }>(function Carte({ profile, qr }, ref) {
  const { snapshot } = useSnapshot();
  const d = profile.summary;
  const m = snapshot.manifest;
  const parl = parlEnVigueur(snapshot.baremes);
  const moy = moyensAnnuels(profile);
  const taux = profile.moyens.find((x) => x.indicateur === "taux_participation_scrutins");
  const h = d.statuts.hatvp_declaration;
  const sc = d.statuts.an_scrutins;
  const actes = d.statuts.actes_officiels;
  const S = { fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif" };
  const kpi = (titre: string, valeur: string, source: string) => (
    <div style={{ border: "1px solid #e5e7eb", borderRadius: 14, padding: "14px 16px", background: "#f9fafb" }}>
      <div style={{ fontSize: 13, color: "#6b7280", textTransform: "uppercase", letterSpacing: 0.5, fontWeight: 600 }}>{titre}</div>
      <div style={{ fontSize: 28, fontWeight: 700, color: "#111827", marginTop: 4 }}>{valeur}</div>
      <div style={{ fontSize: 12, color: "#6b7280", marginTop: 4 }}>Source : {source}</div>
    </div>
  );
  return (
    <div style={{ position: "fixed", left: -10000, top: 0, zIndex: -1 }} aria-hidden>
      <div ref={ref} style={{ ...S, width: 1200, height: 675, background: "#ffffff", color: "#111827", padding: 40, boxSizing: "border-box", display: "flex", flexDirection: "column" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
          <div>
            <div style={{ fontSize: 14, fontWeight: 700, color: "#1d4ed8", letterSpacing: 1 }}>OTTP · FICHE VÉRIFIÉE — VUE A (FAITS & SOURCES OFFICIELLES)</div>
            <div style={{ fontSize: 44, fontWeight: 800, marginTop: 8, lineHeight: 1.05 }}>{d.prenom} {d.nom}</div>
            <div style={{ fontSize: 20, color: "#374151", marginTop: 6 }}>{d.fonctionActuelle}</div>
            <div style={{ fontSize: 16, color: "#6b7280", marginTop: 2 }}>{d.groupe ?? ""}</div>
          </div>
          <div style={{ display: "flex", gap: 16 }}>
            {[[d.urlAN.includes("senat.fr") ? "Fiche Sénat" : d.urlAN.includes("europarl") ? "Fiche Parlement européen" : d.urlAN.includes("assemblee-nationale") ? "Fiche AN" : "Fiche officielle", qr.an], ["Fiche HATVP", qr.hatvp]].map(([t, src]) => src && (
              <div key={t} style={{ textAlign: "center" }}>
                <img src={src} width={130} height={130} alt="" style={{ display: "block" }} />
                <div style={{ fontSize: 12, color: "#374151", marginTop: 4, fontWeight: 600 }}>{t}</div>
              </div>
            ))}
          </div>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 14, marginTop: 28 }}>
          {d.enExercice && (d.chambre === "AN" || d.chambre === "SENAT")
            ? kpi("Indemnité parlementaire", `${eur(parl.total_brut)} brut/mois`, "Assemblée nationale, fiche n° 7")
            : kpi("Statut", d.statutExercice, d.institutions.join(" · "))}
          {kpi("Moyens annuels gérés", moy.total !== null ? (eur(moy.total) ?? "") : "Non publié", "AN — DFP + crédit collaborateurs")}
          {kpi("Participation aux scrutins", taux?.valeur !== null && taux?.valeur !== undefined ? (pct(taux.valeur) ?? "") : sc?.statut === "NON_APPLICABLE" ? "Non applicable" : "Données insuffisantes",
            presidenceDeSeance(sc?.message_transparence)
              ? "dont « non-votant » de droit (présidence de séance) — scrutins publics AN"
              : sc?.details ? `${sc.details.participations} / ${sc.details.scrutins_tenus} scrutins publics AN` : "scrutins publics AN")}
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginTop: 14, fontSize: 15 }}>
          <div style={{ border: "1px solid #e5e7eb", borderRadius: 14, padding: "12px 16px" }}>
            <strong>HATVP :</strong>{" "}
            {h?.statut === "DISPONIBLE" ? `déclaration publiée (dépôt du ${dateFr(h.date_donnee)})` : h ? `non encore publiée au ${dateFr(h.date_donnee)}` : "statut indisponible"}
            <span style={{ color: "#6b7280" }}> · {profile.declarations.length} déclaration(s) dans l'Open Data</span>
          </div>
          <div style={{ border: "1px solid #e5e7eb", borderRadius: 14, padding: "12px 16px" }}>
            <strong>Mandats :</strong> {profile.mandats.length} recensés{d.cumul ? " · période(s) de cumul" : ""}
            <span style={{ color: "#6b7280" }}> · Actes CC : {actes?.statut === "DISPONIBLE" ? `${profile.actes.length} mention(s)` : "aucun recensé"}</span>
          </div>
        </div>
        <div style={{ marginTop: "auto", display: "flex", justifyContent: "space-between", alignItems: "flex-end", fontSize: 13, color: "#4b5563", borderTop: "1px solid #e5e7eb", paddingTop: 12 }}>
          <div>
            🔒 Snapshot officiel du {snapshotDate(m.version, m.generated_at)} (v{m.version}) · SHA-256 <span style={{ fontFamily: "ui-monospace, Menlo, monospace" }}>{m.sha256.slice(0, 16)}…</span>
            <br />Sources : Assemblée nationale, HATVP, Répertoire national des élus, DILA — Open Data public. Généré localement le {new Date().toLocaleDateString("fr-FR")}.
          </div>
          <div style={{ fontWeight: 700, color: "#1d4ed8" }}>Observatoire de la Transparence<br />et des Trajectoires Politiques</div>
        </div>
      </div>
    </div>
  );
});
