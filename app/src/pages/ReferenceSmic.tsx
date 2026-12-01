import { useSnapshot } from "../App";
import CalculationBreakdown from "../components/CalculationBreakdown";
import { dateFr, eur } from "../lib/format";
import { calculSmic } from "../lib/smic";
import type { ReactNode } from "react";

/** Fiche étalon « REF:SMIC » : un(e) salarié(e) au SMIC à temps plein, sur les mêmes indicateurs que les élus. */
export default function ReferenceSmic() {
  const { snapshot } = useSnapshot();
  const r = snapshot.smic;
  const c = calculSmic(r);
  const aa = r.agirc_arrco;
  return (
    <article>
      <a href="#/" className="no-print text-sm text-fact underline">← Explorateur</a>
      <header className="card mt-2 border-2 border-ok/40 p-4 sm:p-5">
        <span className="chip border-ok/50 text-ok">{r.badge}</span>
        <h1 className="mt-2 text-2xl font-bold tracking-tight sm:text-3xl">{r.nom}</h1>
        <p className="mt-1 text-sm text-muted">{r.description}</p>
        <p className="mt-1 text-xs text-muted">Identifiant : <code>{r.id}</code> · paramètres vérifiés le {dateFr(r.date_verification)}</p>
      </header>

      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Carte titre="SMIC mensuel (35 h)">
          <div className="text-2xl font-semibold tabular-nums">{eur(c.brutMensuel, true)} <span className="text-sm font-normal text-muted">brut</span></div>
          <div className="text-lg font-semibold tabular-nums">{eur(c.netMensuel, true)} <span className="text-sm font-normal text-muted">net</span></div>
          <CalculationBreakdown lignes={[
            { libelle: `Taux horaire brut ${eur(c.periode.horaire_brut, true)} × 151,67 h`, valeur: eur(c.brutMensuel, true) },
            { op: "−", libelle: "Cotisations et contributions salariales (indicatif)", valeur: eur(c.brutMensuel - c.netMensuel, true) },
            { op: "=", libelle: "SMIC net mensuel", valeur: eur(c.netMensuel, true) },
          ]} liens={[{ libelle: c.periode.reference, url: c.periode.source_url }, { libelle: "service-public.fr", url: r.smic.page_service_public }]}
            note={`En vigueur depuis le ${dateFr(c.periode.date_debut)}. ${c.periode.note ?? ""}`} />
        </Carte>
        <Carte titre="Cumul net sur 10 ans">
          <div className="text-2xl font-semibold tabular-nums">{eur(c.cumulNet10)}</div>
          <CalculationBreakdown lignes={c.lignes.net10} note="Euros constants 2026, sans revalorisation." />
        </Carte>
        <Carte titre={`Cumul net carrière (${c.annees} ans)`}>
          <div className="text-2xl font-semibold tabular-nums">{eur(c.cumulNetCarriere)}</div>
          <CalculationBreakdown lignes={c.lignes.netCarriere} liens={[{ libelle: "172 trimestres (LFSS 2026)", url: r.carriere.source_url }]} />
        </Carte>
        <Carte titre={`Retraite à taux plein à ${r.carriere.age_depart} ans`}>
          <div className="text-2xl font-semibold tabular-nums">{eur(c.retraiteMensuelle)} <span className="text-sm font-normal text-muted">brut/mois</span></div>
          <CalculationBreakdown lignes={c.lignes.total} />
        </Carte>
      </div>

      <section className="mt-5 grid gap-3 lg:grid-cols-2">
        <div className="card p-4">
          <h2 className="font-semibold">Régime général (CNAV)</h2>
          <p className="mt-1 text-xs text-muted">{r.regime_general.regle}</p>
          <CalculationBreakdown ouvert lignes={c.lignes.cnav} liens={[{ libelle: "Info Retraite", url: r.regime_general.source_url }, { libelle: "PASS 2026 (Urssaf)", url: r.regime_general.pass_source_url }]} note={r.regime_general.note} />
        </div>
        <div className="card p-4">
          <h2 className="font-semibold">Retraite complémentaire Agirc-Arrco</h2>
          <p className="mt-1 text-xs text-muted">{aa.regle}</p>
          <CalculationBreakdown ouvert lignes={c.lignes.agirc}
            liens={[{ libelle: "Valeur d'achat", url: aa.source_achat_url }, { libelle: "Valeur de service", url: aa.source_service_url }, { libelle: "Taux 2026", url: aa.source_cotisation_url }]}
            note={c.valeurService.confiance !== "officielle" ? `Valeur de service : ${aa.valeur_service_point.find((v) => v.valeur === c.valeurService.valeur)?.note ?? "à vérifier"}` : undefined} />
        </div>
      </section>

      <section className="card mt-5 p-4 text-sm">
        <h2 className="font-semibold">Hypothèses et limites</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-muted">
          {[...r.carriere.hypotheses, ...r.limites].map((h) => <li key={h}>{h}</li>)}
        </ul>
      </section>
    </article>
  );
}

function Carte({ titre, children }: { titre: string; children: ReactNode }) {
  return <div className="card flex flex-col gap-1 border-t-4 border-t-ok p-3"><div className="label">{titre}</div>{children}</div>;
}
