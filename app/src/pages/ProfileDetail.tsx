import { useMemo, useState, type ReactNode } from "react";
import { useSnapshot } from "../App";
import { getProfile } from "../lib/db";
import { ageAns, dateFr, dureeTexte, eur, pct, snapshotDate } from "../lib/format";
import {
  ageLegal, anneesDeMandat, cumulBrut, lignesCumulCarriere, lignesIndemniteBrute, lignesIndemniteNette, moyensAnnuels,
  parlEnVigueur, premierMandat, presidenceDeSeance,
} from "../lib/calc";
import { SourceBadge, StatusDot, TransparencyBadge } from "../components/Badges";
import CalculationBreakdown, { type Ligne } from "../components/CalculationBreakdown";
import TabParcours from "../components/profile/TabParcours";
import TabFinances from "../components/profile/TabFinances";
import TabRetraite from "../components/profile/TabRetraite";
import TabAudit from "../components/profile/TabAudit";
import TabActes from "../components/profile/TabActes";
import VerifiedCardExport from "../components/VerifiedCardExport";
import ComparaisonSmic from "../components/ComparaisonSmic";
import type { Institution, Profile } from "../lib/types";

export type Vue = "A" | "B";
const TABS = [
  { id: "parcours", label: "Parcours" },
  { id: "finances", label: "Finances & HATVP" },
  { id: "retraite", label: "Retraite" },
  { id: "audit", label: "Audit & Réseau" },
  { id: "actes", label: "Actes officiels" },
] as const;
type TabId = (typeof TABS)[number]["id"];

export const INSTITUTIONS: Record<Institution, string> = {
  AN: "Assemblée nationale", SENAT: "Sénat", PE: "Parlement européen", GOUV: "Gouvernement",
};
const RNE_PAGE = "https://www.data.gouv.fr/fr/datasets/repertoire-national-des-elus-1/";

export default function ProfileDetail({ id }: { id: string }) {
  const { snapshot, deputes } = useSnapshot();
  const profile = useMemo(() => getProfile(snapshot, id, deputes), [snapshot, id, deputes]);
  const [vue, setVue] = useState<Vue>(() => {
    try { return (sessionStorage.getItem("ottp-vue") as Vue) || "A"; } catch { return "A"; }
  });
  const [tab, setTab] = useState<TabId>("parcours");
  const changeVue = (v: Vue) => { setVue(v); try { sessionStorage.setItem("ottp-vue", v); } catch { /* ignore */ } };

  if (!profile) {
    return <div className="card p-6"><p>Fiche introuvable.</p><a className="text-fact underline" href="#/">Retour à l'explorateur</a></div>;
  }
  const d = profile.summary;
  const age = ageAns(d.dateNaissance);
  const premier = premierMandat(profile.mandats.filter((m) => m.date_debut));
  const annees = anneesDeMandat(profile.mandats.filter((m) => m.date_debut));
  const liens: [string, string | undefined][] = [
    ["Assemblée nationale", d.urls.AN], ["Sénat", d.urls.SENAT], ["Parlement européen", d.urls.PE], ["HATVP", d.urls.HATVP ?? d.urlHatvp ?? undefined],
  ];

  return (
    <article>
      <a href="#/" className="no-print text-sm text-fact underline">← Explorateur</a>

      <header className="card mt-2 p-4 sm:p-5 print:border-0 print:p-0">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0">
            <div className="mb-1 flex flex-wrap gap-1">
              <span className={`chip ${d.enExercice ? "border-ok/50 text-ok" : "text-muted"}`}>{d.statutExercice}</span>
              {d.institutions.map((i) => <span key={i} className="chip">{INSTITUTIONS[i]}</span>)}
            </div>
            <h1 className="text-2xl font-bold tracking-tight sm:text-3xl print:text-xl">{d.prenom} {d.nom}</h1>
            <p className="mt-1 text-sm">{d.fonctionActuelle}{d.enExercice && d.chambre === "AN" && d.departement ? ` — ${d.departement}${d.circonscription ? ` (${d.circonscription.split("-")[1]}e circ.)` : ""}` : ""}</p>
            <p className="mt-1 text-sm text-muted">
              {d.groupe ?? "Groupe non renseigné"}
              {age !== null && <> · {age} ans</>}
              {d.debutMandatCourant && <> · en fonction depuis le {dateFr(d.debutMandatCourant)}</>}
            </p>
            <p className="mt-1 text-sm text-muted">
              Ancienneté politique visible : <strong className="text-ink">{dureeTexte(Math.round(annees * 365.25))} de mandat</strong>
              {premier && <> depuis le {dateFr(premier)}</>}
              <span className="ml-1 align-middle"><SourceBadge small preuve={{
                titre: "Ancienneté politique", source: "Union des périodes de mandat datées : AN (depuis 1997), Sénat, Parlement européen, RNE, déclarations HATVP.",
                url: "https://data.assemblee-nationale.fr/", formule: "Σ durées des périodes couvertes par au moins un mandat (chevauchements comptés une fois)",
                note: "Les mandats dont la source ne publie pas les dates (mandats locaux listés par le Sénat) ne sont pas comptés." }} /></span>
            </p>
            <nav className="no-print mt-3 flex flex-wrap gap-2 text-sm" aria-label="Pages officielles">
              {liens.filter(([, u]) => u).map(([l, u]) => <a key={l} className="btn" href={u} target="_blank" rel="noreferrer noopener">{l} ↗</a>)}
              <a className="btn" href={RNE_PAGE} target="_blank" rel="noreferrer noopener">RNE ↗</a>
            </nav>
          </div>
          <div className="no-print flex shrink-0 flex-col gap-2 lg:items-end">
            <ViewSwitch vue={vue} onChange={changeVue} />
            <VerifiedCardExport profile={profile} />
            <ComparaisonSmic profile={profile} />
          </div>
        </div>
        <div className="no-print mt-3 flex flex-wrap gap-1">
          <StatusDot statut={d.statuts.an_fiche?.statut} label="Fiche officielle" />
          <StatusDot statut={d.statuts.rne?.statut} label="RNE" />
          <StatusDot statut={d.statuts.hatvp_declaration?.statut} label="HATVP" />
          <StatusDot statut={d.statuts.an_scrutins?.statut} label="Scrutins" />
          <StatusDot statut={d.statuts.retraite_estimation?.statut} label="Retraite (B)" />
          <StatusDot statut={d.statuts.actes_officiels?.statut} label="Actes" />
        </div>
      </header>

      {vue === "B" && (
        <div className="sticky top-[42px] z-30 mt-3 rounded-xl border-2 border-sim bg-panel/95 px-3 py-2 text-xs backdrop-blur sm:text-sm print:static" role="note">
          <strong className="text-sim">VUE B — Simulateur pédagogique d'indemnités nettes cumulées.</strong>{" "}
          Modèle purement mathématique : il ne tient compte ni de la situation familiale, ni de la fiscalité réelle, ni du
          patrimoine antérieur. Les montants sont des estimations non opposables.
        </div>
      )}

      <Kpis profile={profile} vue={vue} />

      <PrintSummary profile={profile} vue={vue} />

      <div className="no-print mt-4 overflow-x-auto border-b border-line" role="tablist" aria-label="Sections de la fiche">
        <div className="flex min-w-max">
          {TABS.map((t) => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} aria-controls={`panel-${t.id}`} id={`tab-${t.id}`}
              className={`tab ${tab === t.id ? "tab-active" : ""}`} onClick={() => setTab(t.id)}>{t.label}</button>
          ))}
        </div>
      </div>
      <section id={`panel-${tab}`} role="tabpanel" aria-labelledby={`tab-${tab}`} className="no-print mt-4">
        {tab === "parcours" && <TabParcours profile={profile} vue={vue} />}
        {tab === "finances" && <TabFinances profile={profile} vue={vue} />}
        {tab === "retraite" && <TabRetraite profile={profile} vue={vue} />}
        {tab === "audit" && <TabAudit profile={profile} />}
        {tab === "actes" && <TabActes profile={profile} />}
      </section>
    </article>
  );
}

function ViewSwitch({ vue, onChange }: { vue: Vue; onChange: (v: Vue) => void }) {
  return (
    <div className="inline-flex rounded-xl border border-line bg-paper p-1" role="radiogroup" aria-label="Double Vue">
      <button role="radio" aria-checked={vue === "A"} onClick={() => onChange("A")}
        className={`rounded-lg px-3 py-2 text-left text-xs font-semibold transition ${vue === "A" ? "bg-fact text-white" : "text-muted hover:text-ink"}`}>
        VUE A<span className="block font-normal">Faits & sources officielles</span>
      </button>
      <button role="radio" aria-checked={vue === "B"} onClick={() => onChange("B")}
        className={`rounded-lg px-3 py-2 text-left text-xs font-semibold transition ${vue === "B" ? "bg-sim text-white" : "text-muted hover:text-ink"}`}>
        VUE B<span className="block font-normal">Simulateur pédagogique</span>
      </button>
    </div>
  );
}

function Kpi({ titre, children, accent }: { titre: string; children: ReactNode; accent: "fact" | "sim" }) {
  return (
    <div className={`card flex flex-col gap-1 border-t-4 p-3 print:break-inside-avoid ${accent === "fact" ? "border-t-fact" : "border-t-sim"}`}>
      <div className="label">{titre}</div>
      {children}
    </div>
  );
}

const NA = (message: string) => ({ statut: "NON_APPLICABLE" as const, date_donnee: null, message_transparence: message, url_source: null });

function Kpis({ profile, vue }: { profile: Profile; vue: Vue }) {
  const { snapshot } = useSnapshot();
  const b = snapshot.baremes;
  const parl = parlEnVigueur(b);
  const d = profile.summary;
  const parlementaireCourant = d.enExercice && (d.chambre === "AN" || d.chambre === "SENAT");
  const cb = cumulBrut(profile.mandats);
  const tauxNet = parl.net_mensuel ? parl.net_mensuel / parl.total_brut : parl.taux_net_indicatif;
  const moy = moyensAnnuels(profile);
  const taux = profile.moyens.find((m) => m.indicateur === "taux_participation_scrutins");
  const sc = d.statuts.an_scrutins;
  const total = profile.retraite.find((r) => r.regime === "TOTAL");
  const al = ageLegal(d.dateNaissance, b);
  const ficheAN = b.references_legales.FICHE_AN_7?.url;
  const ord = b.references_legales.ORD_58_1210?.url;
  const dfp = b.parlementaires.moyens.dotation_fonctionnement_parlementaire.at(-1);
  const collab = b.parlementaires.moyens.credit_collaborateurs.at(-1);

  return (
    <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 print:grid-cols-4 print:gap-2">
      {vue === "A" ? (
        <Kpi titre="Indemnité parlementaire (barème)" accent="fact">
          {parlementaireCourant ? <>
            <div className="text-2xl font-semibold tabular-nums">{eur(parl.total_brut, true)} <span className="text-sm font-normal text-muted">brut/mois</span></div>
            <CalculationBreakdown lignes={lignesIndemniteBrute(b)} titre="Détail du brut" liens={[{ libelle: "Ordonnance 58-1210", url: ord }, { libelle: "Fiche AN n° 7", url: ficheAN }]} />
            <p className="text-sm">Net officiel : <strong className="tabular-nums">{eur(parl.net_mensuel ?? null, true) ?? "non publié"}</strong></p>
            <CalculationBreakdown lignes={lignesIndemniteNette(b)} titre="Détail du net" liens={[{ libelle: "Fiche AN n° 7 (retenues)", url: ficheAN }]} />
            <SourceBadge preuve={{ titre: "Indemnité parlementaire", valeur: eur(parl.total_brut, true), source: "Assemblée nationale — fiche de synthèse n° 7 (montants depuis le 01/01/2024).", url: parl.source_url ?? ficheAN, confiance: parl.confiance, note: d.chambre === "SENAT" ? "Indemnité identique pour les sénateurs (ordonnance 58-1210)." : null }} />
          </> : <TransparencyBadge s={NA(d.chambre === "PE" ? "Député(e) européen(ne) : rémunération fixée par le statut des députés au Parlement européen (voir Finances)." :
            d.chambre === "GOUV" ? "Membre du Gouvernement : traitement fixé par le décret n° 2012-983 (voir Parcours)." :
              "Aucun mandat parlementaire en cours : barème non applicable à ce jour. Les montants passés figurent dans le parcours (Vue B).")} />}
        </Kpi>
      ) : (
        <Kpi titre="Cumul perçu carrière (net estimé)" accent="sim">
          {cb.total !== null ? <div className="text-2xl font-semibold tabular-nums">{eur(cb.total * tauxNet)}</div>
            : <TransparencyBadge s={{ statut: "DONNEES_INSUFFISANTES", date_donnee: null, message_transparence: "Aucun mandat avec barème estimable (barèmes disponibles à partir de 1997).", url_source: null }} compact />}
          <p className="text-xs text-muted">Brut estimé {eur(cb.total) ?? "—"}{cb.incomplets.length ? ` · ${cb.incomplets.length} mandat(s) sans barème exclu(s)` : ""}</p>
          {cb.total !== null && <CalculationBreakdown estimation lignes={lignesCumulCarriere(profile.mandats, tauxNet)}
            liens={[{ libelle: "Barèmes (ord. 58-1210)", url: ord }, { libelle: "Fiche AN n° 7", url: ficheAN }]}
            note="Détail période par période et écrêtements : onglet Parcours, « Détail du calcul » de chaque mandat." />}
        </Kpi>
      )}
      <Kpi titre="Moyens annuels gérés" accent="fact">
        {moy.total !== null ? <>
          <div className="text-2xl font-semibold tabular-nums">{eur(moy.total)}</div>
          <CalculationBreakdown lignes={[
            { libelle: `DFP : ${eur(dfp?.montant_mensuel ?? null, true)} × 12 mois`, valeur: eur(moy.dfp) },
            { op: "+", libelle: `Crédit collaborateurs : ${eur(collab?.montant_mensuel ?? null)} × 12 mois`, valeur: eur(moy.collab) },
            { op: "=", libelle: "Enveloppes annuelles (hors indemnité)", valeur: eur(moy.total) },
          ]} liens={[{ libelle: "Fiche AN n° 7", url: ficheAN }]} note="Enveloppes de fonctionnement mises à disposition, non versées au député." />
        </> : <TransparencyBadge s={d.enExercice && d.chambre === "AN" ? { statut: "DONNEES_INSUFFISANTES", date_donnee: null, url_source: ficheAN ?? null,
          message_transparence: profile.moyens.find((m) => m.indicateur === "dfp_mensuelle")?.note ?? "Montant non publié." } :
          NA(d.chambre === "SENAT" ? "Moyens des sénateurs non encore intégrés (barème Sénat non recoupé)." : "Moyens matériels liés à un mandat de député en cours uniquement.")} compact />}
      </Kpi>
      <Kpi titre="Assiduité aux scrutins" accent="fact">
        {taux && taux.valeur !== null ? <>
          <div className="text-2xl font-semibold tabular-nums">{pct(taux.valeur)}</div>
          {sc?.details && <CalculationBreakdown lignes={[
            { libelle: "Participations (pour, contre, abstention, non-votant)", valeur: String(sc.details.participations) },
            { op: "÷", libelle: `Scrutins publics tenus depuis le ${dateFr(taux.periode_debut)}`, valeur: String(sc.details.scrutins_tenus) },
            { op: "=", libelle: "Taux de participation", valeur: pct(taux.valeur) },
          ]} liens={[{ libelle: "Scrutins AN (Open Data)", url: taux.source_url }]} note="Ne mesure ni le travail en commission ni l'activité en circonscription." />}
        </> : <TransparencyBadge s={sc} compact />}
        {presidenceDeSeance(sc?.message_transparence) && <p className="rounded bg-warn/10 p-1 text-xs text-warn">Présidence de séance : participation « non-votant » de droit.</p>}
      </Kpi>
      {vue === "B" ? (
        <Kpi titre="Retraite estimée (droits à date)" accent="sim">
          {total && total.pension_brute_mensuelle_estimee !== null ? <>
            <div className="text-2xl font-semibold tabular-nums">{eur(total.pension_brute_mensuelle_estimee)} <span className="text-sm font-normal text-muted">brut/mois</span></div>
            <CalculationBreakdown estimation lignes={profile.retraite.filter((r) => r.regime !== "TOTAL" && r.pension_brute_mensuelle_estimee !== null).map((r, i): Ligne => ({
              op: i ? "+" : "", libelle: ({ AN: "Caisse des députés", SENAT: "Caisse des sénateurs", PE: "Parlement européen", IRCANTEC: "IRCANTEC" } as Record<string, string>)[r.regime] ?? r.regime,
              valeur: eur(r.pension_brute_mensuelle_estimee),
            })).concat([{ op: "=", libelle: "Total brut mensuel", valeur: eur(total.pension_brute_mensuelle_estimee) }])}
              note="Formule de chaque régime : onglet Retraite." />
          </> : <TransparencyBadge s={d.statuts.retraite_estimation} compact />}
        </Kpi>
      ) : (
        <Kpi titre="Âge légal d'ouverture (retraite)" accent="fact">
          <div className="text-2xl font-semibold tabular-nums">{al ? `${Math.floor(al.mois / 12)} ans${al.mois % 12 ? ` ${al.mois % 12} mois` : ""}` : "—"}</div>
          <p className="text-xs text-muted">{al ? `soit le ${al.date.toLocaleDateString("fr-FR")}` : "date de naissance non publiée"} · montant → Vue B</p>
          <SourceBadge preuve={{ titre: "Âge légal d'ouverture", source: "Code de la sécurité sociale L161-17-2 modifié par la LFSS 2026 (art. 105).", url: b.retraite.age_legal_fr.source_url, formule: "âge selon la date de naissance (table légale)" }} />
        </Kpi>
      )}
    </div>
  );
}

/** Résumé imprimable : une seule page A4 (le détail interactif est masqué à l'impression). */
function PrintSummary({ profile, vue }: { profile: Profile; vue: Vue }) {
  const { snapshot } = useSnapshot();
  const m = snapshot.manifest;
  const datees = profile.mandats.filter((x) => x.date_debut).slice(0, 14);
  const h = profile.summary.statuts.hatvp_declaration;
  return (
    <section className="hidden print:mt-3 print:block print:text-[9pt]">
      <h2 className="mb-1 text-[10pt] font-semibold">Parcours ({profile.mandats.length} mandats recensés{datees.length < profile.mandats.length ? `, ${datees.length} plus récents ci-dessous` : ""})</h2>
      <table className="w-full border-collapse text-[8pt]">
        <tbody>
          {datees.map((x) => (
            <tr key={x.id_mandat} className="border-b border-line">
              <td className="whitespace-nowrap py-0.5 pr-2">{dateFr(x.date_debut)} → {x.en_cours ? "en cours" : dateFr(x.date_fin)}</td>
              <td className="py-0.5 pr-2">{x.libelle}{x.territoire_libelle ? ` — ${x.territoire_libelle}` : ""}</td>
              <td className="py-0.5 text-right">{x.est_cumul_mandat ? "cumul" : ""}{vue === "B" && x.cumul_periode_estime ? ` ${eur(x.cumul_periode_estime)}` : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2"><strong>HATVP :</strong> {h?.message_transparence ?? "statut indisponible"}</p>
      <p className="mt-1"><strong>Actes :</strong> {profile.summary.statuts.actes_officiels?.message_transparence.split(". ")[0] ?? "—"}.</p>
      <p className="mt-2 border-t border-line pt-1 text-[7.5pt] text-muted">
        OTTP — Snapshot officiel du {snapshotDate(m.version, m.generated_at)} · SHA-256 {m.sha256.slice(0, 16)}… · Sources : Assemblée nationale, Sénat,
        Parlement européen, HATVP, RNE, DILA (Open Data). {vue === "B" ? "Vue B : estimations pédagogiques non opposables." : "Vue A : faits et barèmes officiels."}
      </p>
    </section>
  );
}
