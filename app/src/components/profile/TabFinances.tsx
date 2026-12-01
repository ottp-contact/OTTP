import { useMemo, useState } from "react";
import { useSnapshot } from "../../App";
import { dateFr, eur, num, pct, RUBRIQUES } from "../../lib/format";
import { parseJson } from "../../lib/db";
import { budgetMensuel, cumulBrut, parlEnVigueur, anneesDeMandat, type HypothesesVueB } from "../../lib/calc";
import type { HatvpDeclaration, HatvpItem, Profile } from "../../lib/types";
import type { Vue } from "../../pages/ProfileDetail";
import { SourceBadge, TransparencyBadge } from "../Badges";
import CalculationBreakdown, { type Ligne } from "../CalculationBreakdown";
import { lignesIndemniteBrute, lignesIndemniteNette } from "../../lib/calc";
import type { Baremes, Moyen } from "../../lib/types";

function lignesMoyen(m: Moyen, b: Baremes): Ligne[] | null {
  const mens = (k: string) => b.parlementaires.moyens[k as "credit_collaborateurs"]?.at(-1)?.montant_mensuel ?? null;
  const parl = b.parlementaires.indemnite_parlementaire.periodes.at(-1)!;
  switch (m.indicateur) {
    case "indemnite_brute_mensuelle": return lignesIndemniteBrute(b);
    case "indemnite_nette_mensuelle": return lignesIndemniteNette(b);
    case "indemnite_brute_annuelle": return [{ libelle: "Indemnité brute mensuelle", valeur: eur(parl.total_brut, true) }, { op: "×", libelle: "12 mois", valeur: "12" }, { op: "=", libelle: "Annuel brut", valeur: eur(m.valeur, true) }];
    case "indemnite_nette_annuelle": return [{ libelle: "Indemnité nette mensuelle", valeur: eur(parl.net_mensuel ?? null, true) }, { op: "×", libelle: "12 mois", valeur: "12" }, { op: "=", libelle: "Annuel net", valeur: eur(m.valeur, true) }];
    case "dfp_annuelle": return [{ libelle: "DFP mensuelle (métropole)", valeur: eur(mens("dotation_fonctionnement_parlementaire"), true) }, { op: "×", libelle: "12 mois", valeur: "12" }, { op: "=", libelle: "DFP annuelle", valeur: eur(m.valeur, true) }];
    case "credit_collaborateurs_annuel": return [{ libelle: "Crédit collaborateurs mensuel", valeur: eur(mens("credit_collaborateurs"), true) }, { op: "×", libelle: "12 mois", valeur: "12" }, { op: "=", libelle: "Crédit annuel", valeur: eur(m.valeur, true) }];
    default: return null;
  }
}

const MOYENS_LIB: Record<string, string> = {
  indemnite_brute_mensuelle: "Indemnité parlementaire brute (mensuelle)",
  indemnite_nette_mensuelle: "Indemnité parlementaire nette (mensuelle)",
  indemnite_brute_annuelle: "Indemnité brute annuelle (année complète)",
  indemnite_nette_annuelle: "Indemnité nette annuelle (année complète)",
  dfp_mensuelle: "Dotation de fonctionnement parlementaire (DFP, mensuelle)",
  dfp_annuelle: "DFP annuelle",
  credit_collaborateurs_mensuel: "Crédit collaborateurs (mensuel, enveloppe max.)",
  credit_collaborateurs_annuel: "Crédit collaborateurs annuel",
};

export default function TabFinances({ profile, vue }: { profile: Profile; vue: Vue }) {
  const { snapshot } = useSnapshot();
  const b = snapshot.baremes;
  const moyens = Object.keys(MOYENS_LIB).map((k) => profile.moyens.find((m) => m.indicateur === k)).filter(Boolean);
  const d = profile.summary;
  const pe = (b as unknown as { deputes_europeens: { periodes: { date_debut: string; montant_mensuel_brut: number; net_mensuel?: number; source_url?: string }[] } }).deputes_europeens.periodes.at(-1);
  return (
    <div className="space-y-6">
      <section>
        <h2 className="mb-2 text-lg font-semibold">Indemnités et enveloppes officielles <span className="text-sm font-normal text-muted">(barèmes AN en vigueur)</span></h2>
        <div className="card divide-y divide-line">
          {moyens.map((m) => m && (
            <div key={m.indicateur} className="p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>{MOYENS_LIB[m.indicateur]}</span>
                <span className="flex items-center gap-2">
                  {m.valeur !== null && m.statut === "DISPONIBLE" ? <strong className="tabular-nums">{eur(m.valeur, true)}</strong> :
                    <span className="chip text-warn border-warn/50" title={m.note ?? ""}>Non publié</span>}
                  <SourceBadge small preuve={{ titre: MOYENS_LIB[m.indicateur], valeur: eur(m.valeur, true), source: "Assemblée nationale — fiche de synthèse n° 7", url: m.source_url, note: m.note }} />
                </span>
              </div>
              {m.valeur !== null && lignesMoyen(m, b) && <CalculationBreakdown lignes={lignesMoyen(m, b)!} liens={[{ libelle: "Fiche AN n° 7", url: m.source_url }]} />}
            </div>
          ))}
        </div>
        {moyens.length === 0 && <p className="card p-3 text-sm text-muted">Barèmes de moyens de l'Assemblée nationale applicables aux seuls députés en exercice.</p>}
        <p className="mt-1 text-xs text-muted">La DFP et le crédit collaborateurs sont des enveloppes de fonctionnement, non une rémunération. Les indemnités spéciales (présidence, questure…) ne sont pas incluses.</p>
      </section>
      {d.enExercice && d.chambre === "PE" && pe && (
        <section className="card p-3 text-sm">
          <h3 className="font-semibold">Rémunération d'un député européen (statut commun, 2025)</h3>
          <p className="mt-1"><strong className="tabular-nums">{eur(pe.montant_mensuel_brut, true)}</strong> brut/mois · <strong className="tabular-nums">{eur(pe.net_mensuel ?? null, true) ?? "—"}</strong> après impôt européen et cotisations</p>
          <CalculationBreakdown lignes={[{ libelle: "Rémunération de base d'un juge à la Cour de justice de l'UE × 38,5 %", valeur: eur(pe.montant_mensuel_brut, true) },
            { op: "−", libelle: "Impôt européen et cotisations sociales", valeur: pe.net_mensuel ? eur(pe.montant_mensuel_brut - pe.net_mensuel, true) : "—" },
            { op: "=", libelle: "Montant après impôt européen", valeur: eur(pe.net_mensuel ?? null, true) }]}
            liens={[{ libelle: "Parlement européen — règles applicables", url: pe.source_url }]} note="Peut être également imposé en France (impôt national)." />
        </section>
      )}

      {vue === "B" && <SimulateurVueB profile={profile} />}

      <HatvpHistorique profile={profile} />
    </div>
  );
}

// ---------------------------------------------------------------------------
function SimulateurVueB({ profile }: { profile: Profile }) {
  const { snapshot } = useSnapshot();
  const c = snapshot.coutVie;
  const parl = parlEnVigueur(snapshot.baremes);
  const ratioOfficiel = parl.net_mensuel ? parl.net_mensuel / parl.total_brut : parl.taux_net_indicatif;
  const [h, setH] = useState<HypothesesVueB>({
    tauxNet: Math.round(ratioOfficiel * 1000) / 10, zone: "paris", typologie: "T3", composition: "personne_seule",
    statutLogement: "locataire", doubleResidence: true,
  });
  const cb = cumulBrut(profile.mandats);
  const annees = anneesDeMandat(profile.mandats);
  const b = useMemo(() => budgetMensuel(c, h), [c, h]);
  const netMensuel = parl.total_brut * (h.tauxNet / 100);
  const netCumul = cb.total !== null ? cb.total * (h.tauxNet / 100) : null;
  const budgetCumul = b.total * annees * 12;
  const smic = c.references_revenus.smic_net_mensuel_35h[c.references_revenus.smic_net_mensuel_35h.length - 1];
  const median = c.references_revenus.salaire_net_median_mensuel_prive_eqtp;
  const set = <K extends keyof HypothesesVueB>(k: K, v: HypothesesVueB[K]) => setH({ ...h, [k]: v });
  const reste = netMensuel - b.total;

  return (
    <section className="rounded-xl border-2 border-sim/60 bg-sim/5 p-4">
      <h2 className="text-lg font-semibold text-sim">Vue B — Indemnités nettes cumulées & budget de vie médian</h2>
      <p className="mt-1 text-xs">Estimation pédagogique : référentiels INSEE / OLAP médians, hors situation familiale, fiscale et patrimoniale réelle.
        {c.logement.statut_verification && <span className="text-warn"> Avertissement : {c.logement.statut_verification.replace(/^NON_RECOUPE\s*:\s*/, "valeurs non recoupées — ").replace(/a_verifier/g, "« à vérifier »")}</span>}</p>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 text-sm">
          <label className="block">
            <span className="label">Ratio net / brut des indemnités : {pct(h.tauxNet)}</span>
            <input type="range" className="w-full accent-[rgb(var(--sim))]" min={70} max={90} step={0.5} value={h.tauxNet}
              onChange={(e) => set("tauxNet", Number(e.target.value))} />
            <span className="text-xs text-muted">Défaut : ratio officiel AN 2024 ({pct(ratioOfficiel * 100)}) — 5 953,34 / 7 637,39.</span>
          </label>
          <label className="block"><span className="label">Zone de résidence</span>
            <select className="input mt-1" value={h.zone} onChange={(e) => set("zone", e.target.value)}>
              <option value="paris">Paris</option><option value="petite_couronne">Petite couronne</option>
              <option value="grande_metropole_province">Grande métropole de province</option><option value="province_hors_metropole">Province hors métropole</option>
            </select></label>
          <div className="grid grid-cols-2 gap-2">
            <label><span className="label">Logement</span>
              <select className="input mt-1" value={h.typologie} onChange={(e) => set("typologie", e.target.value)}>
                {Object.entries(c.logement.surface_reference_m2).map(([t, s]) => <option key={t} value={t}>{t} ({s} m²)</option>)}
              </select></label>
            <label><span className="label">Ménage</span>
              <select className="input mt-1" value={h.composition} onChange={(e) => set("composition", e.target.value as HypothesesVueB["composition"])}>
                <option value="personne_seule">Personne seule</option><option value="couple">Couple</option>
              </select></label>
          </div>
          <label className="block"><span className="label">Statut d'occupation</span>
            <select className="input mt-1" value={h.statutLogement} onChange={(e) => set("statutLogement", e.target.value as HypothesesVueB["statutLogement"])}>
              <option value="locataire">Locataire (loyer médian)</option><option value="proprietaire_credit">Propriétaire avec crédit</option><option value="proprietaire_sans_credit">Propriétaire sans crédit</option>
            </select></label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={h.doubleResidence} onChange={(e) => set("doubleResidence", e.target.checked)} />
            Double résidence (pied-à-terre T2 à Paris)</label>
          {h.doubleResidence && snapshot.baremes.parlementaires.moyens.dotation_hebergement_paris_max && (
            <p className="text-xs text-muted">Rappel (fait, Vue A) : l'AN peut rembourser un pied-à-terre jusqu'à {eur(snapshot.baremes.parlementaires.moyens.dotation_hebergement_paris_max.montant_mensuel)}/mois (dotation d'hébergement) — non déduite ici.</p>
          )}
        </div>

        <div className="space-y-2 text-sm">
          <Ligne label="Indemnité nette mensuelle (barème actuel)" v={eur(netMensuel)} />
          <Ligne label={`Logement (${h.zone.replace(/_/g, " ")})`} v={`− ${eur(b.logement)}`} />
          {b.secondLogement > 0 && <Ligne label="Pied-à-terre parisien" v={`− ${eur(b.secondLogement)}`} />}
          <Ligne label="Panier de consommation médian" v={`− ${eur(b.panier)}`} />
          <div className="border-t border-sim/40 pt-2"><Ligne label="Reste mensuel estimé" v={eur(reste)} strong /></div>
          <CalculationBreakdown estimation lignes={[
            { libelle: `Indemnité brute ${eur(parl.total_brut, true)} × ratio net/brut ${pct(h.tauxNet)}`, valeur: eur(netMensuel, true) },
            { op: "−", libelle: h.statutLogement === "locataire" ? `Loyer : ${c.logement.zones[h.zone].loyer_median_eur_m2} €/m² × ${c.logement.surface_reference_m2[h.typologie]} m²`
              : h.statutLogement === "proprietaire_credit" ? `Mensualité : ${c.logement.zones[h.zone].prix_median_achat_eur_m2} €/m² × ${c.logement.surface_reference_m2[h.typologie]} m² − apport ${c.logement.credit_immobilier_reference.apport_pct} %, ${c.logement.credit_immobilier_reference.taux_annuel_pct} % sur ${c.logement.credit_immobilier_reference.duree_annees} ans`
              : "Logement sans loyer ni crédit", valeur: eur(b.logement, true) },
            ...(b.secondLogement ? [{ op: "−" as const, libelle: `Pied-à-terre T2 à Paris : ${c.logement.zones.paris.loyer_median_eur_m2} €/m² × ${c.logement.surface_reference_m2.T2} m²`, valeur: eur(b.secondLogement, true) }] : []),
            { op: "−", libelle: `Panier médian (${Object.keys(c.panier_consommation_courante.postes).length} postes, ${h.composition === "couple" ? "couple" : "personne seule"})`, valeur: eur(b.panier, true) },
            { op: "=", libelle: "Reste mensuel estimé", valeur: eur(reste, true) },
          ]} liens={[{ libelle: "INSEE — Budget de famille", url: c.meta.sources.INSEE_BDF?.url }, { libelle: "OLAP", url: c.meta.sources.OLAP?.url }]} />
          <div className="mt-2 grid grid-cols-2 gap-2 text-center text-xs">
            <div className="rounded-lg bg-panel p-2"><div className="text-muted">SMIC net</div><div className="font-semibold">{eur(smic.valeur)}</div><div>× {(netMensuel / smic.valeur).toFixed(1)}</div></div>
            <div className="rounded-lg bg-panel p-2"><div className="text-muted">Salaire net médian ({median.annee})</div><div className="font-semibold">{eur(median.valeur)}</div><div>× {(netMensuel / median.valeur).toFixed(1)}</div></div>
          </div>
          <div className="mt-3 rounded-lg bg-panel p-3">
            <div className="label">Sur la carrière visible ({annees.toFixed(1)} ans de mandat)</div>
            {netCumul !== null ? <>
              <Ligne label="Indemnités nettes cumulées (tous mandats estimables)" v={eur(netCumul)} strong />
              <Ligne label="Budget de vie médian sur la même durée" v={`− ${eur(budgetCumul)}`} />
              <Ligne label="Solde théorique" v={eur(netCumul - budgetCumul)} />
              <CalculationBreakdown estimation lignes={[
                { libelle: "Cumul brut estimé (tous mandats estimables)", valeur: eur(cb.total) },
                { op: "×", libelle: "Ratio net / brut", valeur: pct(h.tauxNet) },
                { op: "=", libelle: "Indemnités nettes cumulées", valeur: eur(netCumul) },
                { op: "−", libelle: `Budget mensuel ${eur(b.total)} × 12 × ${annees.toFixed(1).replace(".", ",")} ans`, valeur: eur(budgetCumul) },
                { op: "=", libelle: "Solde théorique", valeur: eur(netCumul - budgetCumul) },
              ]} />
            </> : <p className="text-xs text-warn">Aucun mandat avec barème estimable : cumul non calculé.</p>}
            {cb.incomplets.length > 0 && <p className="mt-1 text-xs text-warn">{cb.incomplets.length} mandat(s) sans barème connu exclu(s) du cumul.</p>}
          </div>
          <SourceBadge preuve={{ titre: "Simulateur Vue B", estimation: true,
            formule: "net = Σ cumuls bruts estimés × ratio net/brut\nbudget = loyer médian €/m² × surface (ou mensualité de crédit) + Σ postes du panier [+ T2 parisien]",
            source: `${c.meta.sources.INSEE_BDF?.titre ?? "INSEE"} ; ${c.meta.sources.OLAP?.titre ?? "OLAP"}`, url: c.meta.sources.INSEE_BDF?.url, note: c.meta.avertissement }} />
        </div>
      </div>
    </section>
  );
}

function Ligne({ label, v, strong }: { label: string; v: string | null; strong?: boolean }) {
  return <div className="flex justify-between gap-3"><span className={strong ? "font-semibold" : ""}>{label}</span><span className={`tabular-nums ${strong ? "font-semibold" : ""}`}>{v ?? "—"}</span></div>;
}

// ---------------------------------------------------------------------------
function HatvpHistorique({ profile }: { profile: Profile }) {
  const s = profile.summary.statuts.hatvp_declaration;
  const decl = [...profile.declarations].sort((a, b) => a.rang_chronologique - b.rang_chronologique);
  const items = useMemo(() => {
    const m = new Map<string, HatvpItem[]>();
    profile.items.forEach((i) => m.set(i.id_declaration, [...(m.get(i.id_declaration) ?? []), i]));
    return m;
  }, [profile.items]);
  const dsp = (s?.details?.dsp as string | undefined) ?? null;
  return (
    <section>
      <h2 className="mb-2 text-lg font-semibold">Historique des déclarations HATVP <span className="text-sm font-normal text-muted">({decl.length}, de la plus récente à la plus ancienne)</span></h2>
      <TransparencyBadge s={s} />
      {dsp && <p className="mt-2 text-xs text-muted">Patrimoine : {dsp}</p>}
      {typeof s?.details?.note_historique === "string" && <p className="mt-1 text-xs text-muted">{s.details.note_historique}</p>}
      <ol className="mt-3 space-y-3">
        {decl.map((d) => <DeclarationCard key={d.id_declaration} d={d} items={items.get(d.id_declaration) ?? []} />)}
      </ol>
      {decl.length === 0 && <p className="mt-3 text-sm text-muted">Aucune déclaration publiée dans l'Open Data HATVP pour cette personne à la date du snapshot.</p>}
    </section>
  );
}

const TYPE_DECL: Record<string, string> = {
  DIA: "Déclaration d'intérêts et d'activités", DIAM: "DIA modificative", DI: "Déclaration d'intérêts", DIM: "Déclaration d'intérêts modificative",
};

function DeclarationCard({ d, items }: { d: HatvpDeclaration; items: HatvpItem[] }) {
  const [open, setOpen] = useState(d.rang_chronologique === 1);
  const bullets = parseJson<string[]>(d.resume_bullet_points, []);
  const parRub = new Map<string, HatvpItem[]>();
  items.forEach((i) => parRub.set(i.rubrique, [...(parRub.get(i.rubrique) ?? []), i]));
  const xml = d.url_document?.replace(/\.pdf$/, ".xml");
  return (
    <li className="card p-3">
      <button className="flex w-full flex-wrap items-start justify-between gap-2 text-left" aria-expanded={open} onClick={() => setOpen(!open)}>
        <div>
          <div className="text-xs text-muted">#{d.rang_chronologique} · déposée le {dateFr(d.date_depot)}{d.date_publication ? ` · publiée le ${dateFr(d.date_publication)}` : ""}</div>
          <div className="font-semibold">{d.type_declaration} — {TYPE_DECL[d.type_declaration] ?? d.libelle_type}</div>
          <div className="text-sm text-muted">{d.mandat_concerne}</div>
        </div>
        <span className="chip">{d.nb_items} élément{d.nb_items > 1 ? "s" : ""}</span>
      </button>
      {open && (
        <div className="mt-3 space-y-3 border-t border-line pt-3 text-sm">
          <ul className="list-disc space-y-1 pl-5">{bullets.slice(0, -1).map((b, i) => <li key={i}>{b}</li>)}</ul>
          {[...parRub.entries()].map(([rub, its]) => (
            <details key={rub} className="rounded-lg bg-paper p-2">
              <summary className="cursor-pointer font-medium">{RUBRIQUES[rub] ?? rub} ({its.length})</summary>
              <ul className="mt-2 space-y-1 text-xs">
                {its.map((i) => (
                  <li key={i.id_item} className="flex flex-wrap justify-between gap-2 border-b border-line pb-1">
                    <span>{[i.organisme, i.description].filter(Boolean).join(" — ") || "Élément sans libellé publié"}
                      {(i.date_debut || i.date_fin) && <span className="text-muted"> ({i.date_debut ?? "?"} → {i.date_fin ?? "…"})</span>}</span>
                    <span className="tabular-nums">{i.montant_statut === "DECLARE" && i.montant !== null
                      ? `${eur(i.montant)}${i.montant_annee ? ` (${i.montant_annee})` : ""}${i.montant_nature === "evaluation" ? " éval." : i.montant_nature ? ` ${i.montant_nature.toLowerCase()}` : ""}`
                      : i.montant_statut === "NON_PUBLIE" ? <em className="text-warn">montant non publié par la HATVP</em> : <em className="text-muted">non chiffré</em>}</span>
                  </li>
                ))}
              </ul>
            </details>
          ))}
          <div className="flex flex-wrap gap-2">
            {d.url_document && <a className="btn text-xs" href={d.url_document} target="_blank" rel="noreferrer noopener">PDF hatvp.fr ↗</a>}
            {xml && <a className="btn text-xs" href={xml} target="_blank" rel="noreferrer noopener">XML Open Data ↗</a>}
            <a className="btn text-xs" href={d.url_fiche_hatvp} target="_blank" rel="noreferrer noopener">Fiche publique ↗</a>
          </div>
          <p className="text-xs text-muted">{num(items.length)} élément(s) importé(s). Rubriques « conjoint » et « collaborateurs » non importées (données de tiers).</p>
        </div>
      )}
    </li>
  );
}
