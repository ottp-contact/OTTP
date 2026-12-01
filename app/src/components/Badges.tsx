import { useState, type ReactNode } from "react";
import Drawer from "./Drawer";
import { dateFr } from "../lib/format";
import type { StatutSource } from "../lib/types";

const STATUT_STYLE: Record<string, { label: string; cls: string; icon: string }> = {
  DISPONIBLE: { label: "Disponible", cls: "text-ok border-ok/40", icon: "●" },
  NON_PUBLIEE_OU_EN_COURS: { label: "Non publiée / en cours", cls: "text-warn border-warn/50", icon: "◐" },
  NON_APPLICABLE: { label: "Non applicable", cls: "text-muted", icon: "○" },
  DONNEES_INSUFFISANTES: { label: "Données insuffisantes", cls: "text-warn border-warn/50", icon: "◐" },
  SOURCE_INDISPONIBLE: { label: "Source indisponible", cls: "text-warn border-warn/50", icon: "⚠" },
  AUCUN_ACTE_RECENSE: { label: "Aucun acte recensé", cls: "text-muted", icon: "○" },
  NON_DISPONIBLE: { label: "Non disponible", cls: "text-warn border-warn/50", icon: "◐" },
};

export function statutLabel(s?: string): string {
  return STATUT_STYLE[s ?? ""]?.label ?? "Statut inconnu";
}

/** Pastille compacte de disponibilité d'une source. */
export function StatusDot({ statut, label }: { statut?: string; label: string }) {
  const st = STATUT_STYLE[statut ?? ""] ?? { label: "Absent", cls: "text-muted", icon: "?" };
  return (
    <span className={`chip ${st.cls}`} title={`${label} : ${st.label}`}>
      <span aria-hidden>{st.icon}</span>{label}
    </span>
  );
}

/** Badge explicite remplaçant toute valeur manquante : reprend le message de transparence et la date. */
export function TransparencyBadge({ s, compact = false }: { s?: StatutSource; compact?: boolean }) {
  if (!s) {
    return <span className="chip text-warn border-warn/50">Statut de source absent du snapshot</span>;
  }
  const st = STATUT_STYLE[s.statut] ?? STATUT_STYLE.SOURCE_INDISPONIBLE;
  return (
    <div className={`rounded-lg border px-3 py-2 text-xs ${st.cls} bg-paper`} role="note">
      <div className="font-semibold">{st.icon} {st.label}{s.date_donnee ? ` — au ${dateFr(s.date_donnee)}` : ""}</div>
      {!compact && <p className="mt-1 text-ink/90">{s.message_transparence}</p>}
      {!compact && s.url_source && (
        <a className="mt-1 inline-block text-fact underline" href={s.url_source} target="_blank" rel="noreferrer noopener">
          Source officielle ↗
        </a>
      )}
    </div>
  );
}

/** Valeur ou badge : jamais « 0 » pour une donnée manquante. */
export function Valeur({ value, fallback, className = "" }: { value: string | null; fallback: ReactNode; className?: string }) {
  if (value === null) return <>{fallback}</>;
  return <span className={className}>{value}</span>;
}

export interface Preuve {
  titre: string;
  valeur?: string | null;
  formule?: string;
  source: string;
  url: string | null | undefined;
  note?: string | null;
  confiance?: string | null;
  estimation?: boolean;
}

/** Badge « source » : ouvre un tiroir de preuve (formule exacte + URL officielle). */
export function SourceBadge({ preuve, small = false }: { preuve: Preuve; small?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}
        className={`chip no-print self-start ${preuve.estimation ? "text-sim border-sim/40" : "text-fact border-fact/40"} ${small ? "px-1.5 text-[10px]" : ""}`}
        aria-label={`Preuve : ${preuve.titre}`}>
        {preuve.estimation ? "≈ calcul" : "§ source"}
      </button>
      <Drawer open={open} onClose={() => setOpen(false)} title={`Preuve — ${preuve.titre}`}>
        {preuve.estimation && (
          <p className="rounded-lg border border-sim/40 bg-sim/10 p-3 text-xs">
            Estimation pédagogique (Vue B) : résultat d'un calcul de l'OTTP, non d'une publication officielle.
          </p>
        )}
        {preuve.valeur && <p className="text-2xl font-semibold tabular-nums">{preuve.valeur}</p>}
        {preuve.formule && (
          <div>
            <div className="label">Formule</div>
            <pre className="mt-1 whitespace-pre-wrap rounded-lg bg-paper p-3 font-mono text-xs">{preuve.formule}</pre>
          </div>
        )}
        <div>
          <div className="label">Source</div>
          <p className="mt-1">{preuve.source}</p>
          {preuve.url && (
            <a className="mt-1 inline-block break-all text-fact underline" href={preuve.url} target="_blank" rel="noreferrer noopener">
              {preuve.url} ↗
            </a>
          )}
        </div>
        {preuve.confiance && (
          <p className="text-xs text-muted">Niveau de confiance du barème : <strong>{preuve.confiance}</strong></p>
        )}
        {preuve.note && <p className="text-xs text-muted">{preuve.note}</p>}
      </Drawer>
    </>
  );
}
