import { useSnapshot } from "../../App";
import { ageAns, dateFr, eur } from "../../lib/format";
import { parseJson } from "../../lib/db";
import { ageLegal } from "../../lib/calc";
import type { Profile, Retraite } from "../../lib/types";
import type { Vue } from "../../pages/ProfileDetail";
import CalculationBreakdown, { type Ligne } from "../CalculationBreakdown";
import { SourceBadge, TransparencyBadge } from "../Badges";

const REGIMES: [string, string, string][] = [
  ["AN", "Caisse de pensions des députés (Assemblée nationale)", "Règlement de la caisse, art. 21 (annuités), 50 (suspension), 51 (cumul)"],
  ["SENAT", "Caisse des retraites des anciens sénateurs", "Réforme du Bureau du Sénat applicable depuis septembre 2023"],
  ["PE", "Parlement européen", "Statut des députés, art. 14 : 3,5 % par an depuis le 14/07/2009, plafond 70 %, 63 ans"],
  ["IRCANTEC", "IRCANTEC (mandats locaux indemnisés, fonctions gouvernementales)", "Retraite complémentaire par points"],
];
const STATUT: Record<string, string> = {
  ESTIMEE: "Estimée", NON_APPLICABLE: "Non applicable", DONNEES_INSUFFISANTES: "Données insuffisantes", NON_MODELISE: "Non modélisé",
};
const nb = (x: unknown, d = 2) => typeof x === "number" ? x.toLocaleString("fr-FR", { maximumFractionDigits: d }) : String(x ?? "—");

type Hyp = Record<string, unknown> & { art51?: { plafond_mensuel: number; total_avant: number; ecretement: number } | null };

/** Texte de la formule reconstruit depuis les champs structurés de `hypotheses_json` (non stocké en base). */
export function formuleRetraite(r: Retraite, h: Hyp): string | null {
  const brut = eur(r.pension_brute_mensuelle_estimee, true);
  if (r.regime === "AN" || r.regime === "SENAT") {
    if (h.assiette_mensuelle == null) return null;
    let f = `${eur(Number(h.assiette_mensuelle), true)} × min(${nb(h.annuites)} ; ${nb(h.max_annuites)}) annuités × ${nb(h.valeur_annuite_pct, 4)} %`;
    if (h.coefficient != null) f += ` × ${nb(h.coefficient)}`;
    if (h.art51 && h.art51.ecretement > 0) f += ` − écrêtement art. 51 ${eur(h.art51.ecretement, true)}`;
    return `${f} = ${brut}\nparamètres en vigueur au ${dateFr(String(h.date_reference_parametres ?? r.date_ouverture_droits ?? ""))} (art. 21 ter)`;
  }
  if (r.regime === "PE") {
    if (h.assiette_mensuelle == null) return null;
    return `${eur(Number(h.assiette_mensuelle), true)} × ${nb(h.taux_pct)} % (${nb(h.annees_depuis_2009)} an(s) × 3,5 %, plafond 70 %) = ${brut}`;
  }
  if (r.regime === "IRCANTEC") {
    if (h.points == null) return null;
    return `${nb(h.points, 1)} points × ${nb(h.valeur_point, 5)} € ÷ 12 = ${brut}`;
  }
  return null;
}

function lignesRegime(r: Retraite, h: Hyp): Ligne[] {
  const L: Ligne[] = [];
  if (r.regime === "AN" || r.regime === "SENAT") {
    L.push({ libelle: "Assiette : indemnité parlementaire mensuelle (base + résidence + fonction)", valeur: eur(Number(h.assiette_mensuelle), true) });
    L.push({ op: "×", libelle: `Annuités validées (plafonnées à ${nb(h.max_annuites)})`, valeur: nb(Math.min(Number(h.annuites), Number(h.max_annuites))),
      sousTexte: `${nb(h.annuites)} annuité(s) — toute fraction de trimestre compte pour 3 mois${h.dont_avant_2018 ? ` ; dont ${nb(h.dont_avant_2018)} avant 2018 valorisée(s) aux règles actuelles` : ""}` });
    L.push({ op: "×", libelle: `Valeur de l'annuité (paramètres au ${dateFr(String(h.date_reference_parametres ?? ""))})`, valeur: `${nb(h.valeur_annuite_pct, 4)} %` });
    if (r.regime === "SENAT") L.push({ op: "×", libelle: "Coefficient Sénat (pensions réduites de 20 % depuis 2023, approximation)", valeur: "0,8" });
    if (h.art51) {
      L.push({ op: "=", libelle: "Pension avant plafond inter-assemblées", valeur: eur((r.pension_brute_mensuelle_estimee ?? 0) + (r.ecretement_mensuel_estime ?? 0), true) });
      L.push({ op: "−", libelle: `Écrêtement art. 51 : AN + Sénat plafonnés à ${eur(h.art51.plafond_mensuel, true)} (réduction au prorata)`, valeur: eur(r.ecretement_mensuel_estime ?? 0, true) });
    }
  } else if (r.regime === "PE") {
    L.push({ libelle: "Assiette : rémunération mensuelle d'un député européen (2025)", valeur: eur(Number(h.assiette_mensuelle), true) });
    L.push({ op: "×", libelle: `${nb(h.annees_depuis_2009)} an(s) depuis le 14/07/2009 × 3,5 % (+ 1/12 par mois complet), plafond 70 %`, valeur: `${nb(h.taux_pct)} %` });
    if (Number(h.annees_avant_2009_non_modelisees) > 0)
      L.push({ op: "", libelle: `Période antérieure au 14/07/2009 : ${nb(h.annees_avant_2009_non_modelisees)} an(s) — régime antérieur, non modélisé`, valeur: "—" });
  } else if (r.regime === "IRCANTEC") {
    const det = (h.detail as [string, number, number, number][] | undefined) ?? [];
    det.forEach(([lib, an, annuel, pts], i) => L.push({ op: i ? "+" : "", libelle: lib, sousTexte: `${nb(an)} an(s) × ${eur(annuel)}/an d'indemnités → points`, valeur: `${nb(pts, 1)} pts` }));
    L.push({ op: "=", libelle: "Points IRCANTEC acquis", valeur: `${nb(h.points, 1)} pts` });
    L.push({ op: "×", libelle: "Valeur du point (2026) ÷ 12 mois", valeur: `${nb(h.valeur_point, 5)} €` });
  }
  L.push({ op: "=", libelle: "Pension brute mensuelle estimée", valeur: eur(r.pension_brute_mensuelle_estimee, true) });
  return L;
}

export default function TabRetraite({ profile, vue }: { profile: Profile; vue: Vue }) {
  const { snapshot } = useSnapshot();
  const b = snapshot.baremes;
  const al = ageLegal(profile.summary.dateNaissance, b);
  const age = ageAns(profile.summary.dateNaissance);
  const total = profile.retraite.find((r) => r.regime === "TOTAL");
  const atteint = al ? al.date <= new Date() : false;
  const ageLegalAns = al ? al.mois / 12 : null;
  const jauge = age !== null && ageLegalAns ? Math.min(100, (age / ageLegalAns) * 100) : null;
  const refs = b.references_legales;

  return (
    <div className="space-y-5">
      <section className="card p-4">
        <h2 className="text-lg font-semibold">Âge légal d'ouverture des droits</h2>
        {al ? (
          <>
            <p className="mt-1 text-sm">{Math.floor(al.mois / 12)} ans{al.mois % 12 ? ` ${al.mois % 12} mois` : ""} — soit le <strong>{al.date.toLocaleDateString("fr-FR")}</strong>
              <span className="ml-1"><SourceBadge small preuve={{ titre: "Âge légal", source: "CSS L161-17-2 modifié par la LFSS 2026 (art. 105).", url: b.retraite.age_legal_fr.source_url }} /></span></p>
            {jauge !== null && (
              <div className="mt-3">
                <div className="h-3 w-full overflow-hidden rounded-full bg-paper"><div className={`h-full ${atteint ? "bg-warn" : "bg-fact"}`} style={{ width: `${jauge}%` }} /></div>
                <div className="mt-1 flex justify-between text-xs text-muted"><span>Âge actuel : {age} ans</span><span>Âge légal : {ageLegalAns?.toFixed(2).replace(".", ",")} ans · Parlement européen : 63 ans</span></div>
              </div>
            )}
          </>
        ) : <p className="mt-1 text-sm text-warn">Date de naissance non publiée : âge légal non déterminable.</p>}
      </section>

      <section>
        <h2 className="mb-1 text-lg font-semibold">Détail par régime {vue === "B" ? <span className="text-sm font-normal text-sim">(estimations — Vue B)</span> : <span className="text-sm font-normal text-muted">(montants en Vue B)</span>}</h2>
        {vue === "B" && total?.pension_brute_mensuelle_estimee != null && (
          <p className="mb-3 text-sm">Montant mensuel brut estimé, tous régimes de mandats : <strong className="text-lg tabular-nums">{eur(total.pension_brute_mensuelle_estimee, true)}</strong></p>
        )}
        <div className="space-y-3">
          {REGIMES.map(([code, lib, regle]) => {
            const r = profile.retraite.find((x) => x.regime === code);
            const h = parseJson<Hyp>(r?.hypotheses_json, {});
            const suspendu = (h.suspendue_art50 as string[] | null | undefined) ?? (h.suspendue ? [String(h.suspendue)] : null);
            return (
              <div key={code} className="card p-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="font-semibold">{lib}</div>
                    <div className="text-xs text-muted">{regle}</div>
                  </div>
                  <div className="text-right">
                    <span className={`chip ${r?.statut === "ESTIMEE" ? "border-ok/40 text-ok" : "text-muted"}`}>{STATUT[r?.statut ?? "NON_APPLICABLE"]}</span>
                    {vue === "B" && r?.pension_brute_mensuelle_estimee != null && <div className="mt-1 text-lg font-semibold tabular-nums">{eur(r.pension_brute_mensuelle_estimee, true)}<span className="text-xs font-normal text-muted"> brut/mois</span></div>}
                  </div>
                </div>
                {r && r.annees_validees != null && <p className="mt-1 text-sm">Durée prise en compte : <strong>{nb(r.annees_validees)} {code === "PE" ? "an(s)" : "annuité(s)"}</strong>{r.date_ouverture_droits ? ` · ouverture des droits le ${dateFr(r.date_ouverture_droits)}` : ""}</p>}
                {!r && <p className="mt-1 text-sm text-muted">Aucun mandat ouvrant des droits dans ce régime parmi les mandats visibles.</p>}
                {suspendu && suspendu.length > 0 && (
                  <p className="mt-2 rounded-lg border border-warn/50 bg-warn/10 p-2 text-xs">
                    Âge d'ouverture atteint, mais <strong>pension suspendue pendant le {suspendu.join(", ")}</strong> (règlement de la caisse AN, art. 50 ; règles analogues au Sénat et au Parlement européen).
                  </p>
                )}
                {vue === "B" && r?.statut === "ESTIMEE" && (
                  <>
                    {formuleRetraite(r, h) && <p className="mt-2 whitespace-pre-line rounded bg-paper p-2 font-mono text-[11px]">{formuleRetraite(r, h)}</p>}
                    <CalculationBreakdown estimation lignes={lignesRegime(r, h)}
                      liens={[{ libelle: "Texte de référence", url: r.source_url ?? refs[r.bareme_reference ?? ""]?.url }]} />
                  </>
                )}
                {r?.limites && <p className="mt-1 text-xs text-warn">{r.limites}</p>}
              </div>
            );
          })}
        </div>
      </section>

      <TransparencyBadge s={profile.summary.statuts.retraite_estimation} />
      <section className="card border-warn/50 p-4 text-sm">
        <h3 className="font-semibold">Ce que l'Open Data ne permet pas de voir</h3>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-muted">
          <li>La carrière hors mandats : emploi salarié privé, profession libérale (barreau, médecine…), fonction publique, entreprise — trimestres, cotisations et pensions correspondantes (régime général, Agirc-Arrco, caisses libérales, SRE…).</li>
          <li>Les mandats antérieurs à 1997 à l'Assemblée et les mandats locaux passés non déclarés à la HATVP.</li>
          <li>Les règles de la caisse AN antérieures à 2018 (base plus large, cotisation facultative) et le régime européen antérieur à 2009 : estimation basse.</li>
          <li>Les rachats, bonifications familiales et majorations ; montants bruts avant prélèvements sociaux et impôt, en euros 2026.</li>
        </ul>
      </section>
    </div>
  );
}
