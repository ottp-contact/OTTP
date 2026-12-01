import { useState } from "react";
import { useSnapshot, type Theme } from "../App";
import { countDeclarationsPersonnes, countScrutins } from "../lib/db";
import { dateFr, num, snapshotDate } from "../lib/format";
import Drawer from "./Drawer";

const SOURCES_LIB: Record<string, string> = {
  an_fiche: "Fiche officielle (AN / Sénat / PE)",
  rne: "Répertoire national des élus",
  an_scrutins: "Scrutins publics AN",
  hatvp_declaration: "Déclarations HATVP",
  retraite_estimation: "Estimation retraite (Vue B)",
  actes_officiels: "Décisions du Conseil constitutionnel",
};

const LIMITES = [
  "Historique des mandats AN (Open Data AMO30) disponible depuis 1997 uniquement ; Sénat et Parlement européen : historiques complets publiés par chaque institution.",
  "Identités fusionnées entre institutions sur nom + prénom + date de naissance : deux homonymes nés le même jour seraient confondus (cas non observé).",
  "Membres du Gouvernement : couverts par l'Open Data de l'AN pour les gouvernements récents ; certains portefeuilles antérieurs (ex. 2000-2007) n'y figurent pas.",
  "Mandats locaux listés par le Sénat sans dates : affichés mais exclus des calculs. Mandats déclarés à la HATVP : dates au mois près.",
  "Barèmes d'indemnité parlementaire disponibles à partir de 1997 : les montants des mandats antérieurs ne sont pas estimés.",
  "Le RNE ne publie que les mandats locaux en cours : les mandats locaux passés ne sont pas visibles.",
  "Mandats européens passés absents des jeux AN / RNE.",
  "HATVP : seules les déclarations publiées en Open Data figurent (essentiellement depuis 2024 pour les députés actuels). Les déclarations de patrimoine des parlementaires sont consultables en préfecture et ne sont jamais publiées en ligne.",
  "Participation : scrutins publics uniquement — ni travail en commission, ni activité en circonscription. La présidence de séance apparaît « non-votant ».",
  "Indemnités des présidents/vice-présidents de département, région et EPCI après le 24/12/2025 (loi n° 2025-1249) non encore intégrées : affichées comme non disponibles.",
  "Retraite : droits liés aux seuls mandats visibles ; carrière privée, rachats et règles antérieures à 2018 non modélisés.",
  "Sanctions disciplinaires internes de l'Assemblée : aucun jeu Open Data structuré, non recensées.",
  "L'empreinte SHA-256 garantit l'intégrité du fichier ; elle ne constitue pas une signature à clé.",
];

export default function TrustBanner({ theme, setTheme, hc, setHc }: {
  theme: Theme; setTheme: (t: Theme) => void; hc: boolean; setHc: (b: boolean) => void;
}) {
  const { snapshot, deputes } = useSnapshot();
  const [open, setOpen] = useState(false);
  const m = snapshot.manifest;
  const scrutins = countScrutins(snapshot);
  const declPers = countDeclarationsPersonnes(snapshot);
  const hatvp = m.statut_sources?.hatvp_declaration ?? {};
  return (
    <>
      <header className="sticky top-0 z-40 border-b border-line bg-panel/95 backdrop-blur no-print">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 text-xs sm:px-6">
          <a href="#/" className="mr-1 text-sm font-bold tracking-tight text-ink no-underline">OTTP</a>
          <button onClick={() => setOpen(true)} className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 text-left text-muted hover:text-ink"
            aria-label="Ouvrir la méthodologie, les sources et les limites">
            <span className="font-medium text-ok">🔒 Mode Hors-Ligne</span>
            <span aria-hidden>•</span>
            <span>Snapshot officiel du {snapshotDate(m.version, m.generated_at)}</span>
            <span aria-hidden>•</span>
            <span className="font-mono" title={`SHA-256 vérifié : ${snapshot.sha256Verifie}`}>SHA-256 : {m.sha256.slice(0, 8)}</span>
            <span className="underline decoration-dotted">Méthodologie</span>
          </button>
          <div className="flex items-center gap-1">
            <button className="btn px-2 py-1 text-xs" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
              aria-label={theme === "dark" ? "Passer en mode clair" : "Passer en mode sombre"}>
              {theme === "dark" ? "☀︎" : "☾"}
            </button>
            <button className={`btn px-2 py-1 text-xs ${hc ? "border-ink" : ""}`} onClick={() => setHc(!hc)}
              aria-pressed={hc} aria-label="Contraste élevé">◐+</button>
          </div>
        </div>
      </header>
      <Drawer open={open} onClose={() => setOpen(false)} title="Méthodologie, Sources & Limites des Données">
        <section>
          <div className="label">Intégrité</div>
          <p className="mt-1">Base <code>observatoire.db</code> version <strong>{m.version}</strong>, générée le {dateFr(m.generated_at)}.
            Empreinte SHA-256 recalculée localement et conforme au manifeste :</p>
          <p className="mt-1 break-all rounded-lg bg-paper p-2 font-mono text-xs">{snapshot.sha256Verifie}</p>
          <p className="mt-1 text-xs text-muted">Mode {snapshot.mode === "desktop" ? "application Desktop (Tauri)" : "Web statique"} — aucune requête vers un serveur de données.</p>
        </section>
        <section>
          <div className="label">Couverture exacte</div>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            <li><strong>{num(deputes.length)}</strong> personnalités politiques, dont <strong>{num(deputes.filter((d) => d.enExercice).length)}</strong> en exercice :
              {" "}{(["AN", "SENAT", "PE", "GOUV"] as const).map((i) => `${{ AN: "Assemblée nationale", SENAT: "Sénat", PE: "Parlement européen", GOUV: "Gouvernement" }[i]} ${num(deputes.filter((d) => d.institutions.includes(i)).length)}`).join(" · ")}.</li>
            <li><strong>{num(hatvp.DISPONIBLE ?? 0)}</strong> déclarations HATVP publiées pour le mandat en cours
              ({num(hatvp.NON_PUBLIEE_OU_EN_COURS ?? 0)} en attente de publication) ; historique de <strong>{num(m.counts.hatvp_declarations)}</strong> déclarations pour {num(declPers)} personnes.
              Seules les déclarations publiées dans l'Open Data figurent (pas de republication des mandats antérieurs).</li>
            {scrutins !== null && <li><strong>{num(scrutins)}</strong> scrutins publics de la XVIIe législature.</li>}
            <li><strong>{num(m.counts.carriere_mandats)}</strong> mandats : AN (depuis 1997), Sénat, Parlement européen (depuis 1979), Gouvernement, mandats locaux en cours (RNE) et mandats déclarés à la HATVP.</li>
            <li><strong>{num(m.counts.actes_officiels)}</strong> mentions nominatives dans des décisions du Conseil constitutionnel.</li>
          </ul>
        </section>
        <section>
          <div className="label">Disponibilité par source</div>
          <table className="mt-1 w-full text-xs">
            <tbody>
              {Object.entries(m.statut_sources ?? {}).map(([k, v]) => (
                <tr key={k} className="border-b border-line">
                  <td className="py-1 pr-2">{SOURCES_LIB[k] ?? k}</td>
                  <td className="py-1 text-right text-muted">{Object.entries(v).map(([s, n]) => `${s.toLowerCase().replace(/_/g, " ")} : ${n}`).join(" · ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section>
          <div className="label">Double Vue</div>
          <p className="mt-1"><strong className="text-fact">Vue A</strong> : faits publiés par une autorité publique et barèmes légaux, chacun relié à sa source.
            <br /><strong className="text-sim">Vue B</strong> : estimations pédagogiques calculées par l'OTTP (indemnités nettes cumulées, retraite, budget INSEE), clairement étiquetées.</p>
          <p className="mt-1 text-xs text-muted">Une donnée manquante n'est jamais affichée comme 0 € ou 0 % : un badge en donne la raison et la date.</p>
        </section>
        <section>
          <div className="label">Références officielles</div>
          <ul className="mt-1 space-y-1">
            {Object.entries(snapshot.baremes.references_legales).map(([k, r]) => (
              <li key={k}><a className="text-fact underline" href={r.url} target="_blank" rel="noreferrer noopener">{r.titre}</a></li>
            ))}
          </ul>
        </section>
        {snapshot.baremes.verifications && (
          <section>
            <div className="label">Vérifications des barèmes</div>
            <ul className="mt-1 space-y-1 text-xs">
              {snapshot.baremes.verifications.map((v) => (
                <li key={v.objet}>{v.objet} — <span className="text-muted">{v.resultat}</span> ({dateFr(v.date)})</li>
              ))}
            </ul>
          </section>
        )}
        <section>
          <div className="label">Limites connues</div>
          <ul className="mt-1 list-disc space-y-1 pl-5">{LIMITES.map((l) => <li key={l}>{l}</li>)}</ul>
        </section>
      </Drawer>
    </>
  );
}
