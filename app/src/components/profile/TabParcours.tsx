import { useState } from "react";
import { useSnapshot } from "../../App";
import { dateFr, dureeTexte, eur, num, TYPE_MANDAT } from "../../lib/format";
import { parseJson } from "../../lib/db";
import type { Mandat, Profile } from "../../lib/types";
import type { Vue } from "../../pages/ProfileDetail";
import { SourceBadge } from "../Badges";
import CalculationBreakdown from "../CalculationBreakdown";
import { lignesMandat, segments } from "../../lib/calc";

const NIVEAUX: Record<string, { label: string; dot: string }> = {
  national: { label: "Parlement", dot: "bg-fact" },
  gouvernement: { label: "Gouvernement", dot: "bg-purple-600" },
  europeen: { label: "Europe", dot: "bg-sky-500" },
  local: { label: "Mandats locaux", dot: "bg-emerald-600" },
};

export default function TabParcours({ profile, vue }: { profile: Profile; vue: Vue }) {
  const { snapshot } = useSnapshot();
  const [actifs, setActifs] = useState<Set<string>>(new Set(Object.keys(NIVEAUX)));
  const [ouvert, setOuvert] = useState<string | null>(null);
  const plafond = snapshot.baremes.parlementaires.plafond_cumul_indemnitaire.controle_officiel;
  const mandats = profile.mandats.filter((m) => actifs.has(m.niveau) && m.dates_connues !== 0);
  const sansDates = profile.mandats.filter((m) => m.dates_connues === 0);
  const toggle = (n: string) => {
    const s = new Set(actifs);
    if (s.has(n)) s.delete(n); else s.add(n);
    setActifs(s);
  };
  const byId = new Map(profile.mandats.map((m) => [m.id_mandat, m]));

  return (
    <div>
      <div className="mb-3 flex flex-wrap gap-2" role="group" aria-label="Filtrer les mandats">
        {Object.entries(NIVEAUX).map(([k, n]) => {
          const c = profile.mandats.filter((m) => m.niveau === k).length;
          return (
            <button key={k} className={`chip ${actifs.has(k) ? "border-ink text-ink" : "text-muted opacity-60"}`} aria-pressed={actifs.has(k)} onClick={() => toggle(k)}>
              <span className={`h-2 w-2 rounded-full ${n.dot}`} aria-hidden />{n.label} ({c})
            </button>
          );
        })}
      </div>
      <p className="mb-3 text-xs text-muted">Sources : AN (depuis 1997), Sénat, Parlement européen (depuis 1979), RNE (mandats locaux en cours) et mandats
        déclarés par l'élu à la HATVP. Les doublons entre sources sont fusionnés au profit de la source la plus officielle.</p>

      <ol className="relative ml-2 border-l-2 border-line">
        {mandats.map((m) => (
          <li key={m.id_mandat} className="relative mb-3 ml-5">
            <span className={`absolute -left-[29px] top-4 h-3.5 w-3.5 rounded-full ring-4 ring-paper ${NIVEAUX[m.niveau]?.dot ?? "bg-muted"}`} aria-hidden />
            <div className="card p-3">
              <button className="flex w-full flex-wrap items-start justify-between gap-2 text-left" aria-expanded={ouvert === m.id_mandat}
                onClick={() => setOuvert(ouvert === m.id_mandat ? null : m.id_mandat)}>
                <div className="min-w-0">
                  <div className="text-xs text-muted">{dateFr(m.date_debut)} → {m.en_cours ? "en cours" : dateFr(m.date_fin)} · {dureeTexte(m.duree_jours)} · {m.source.split(":")[0].replace("_AMO30", "").replace("HATVP", "déclaré HATVP")}</div>
                  <div className="font-semibold">{m.fonction && m.niveau !== "national" ? m.fonction : m.libelle}</div>
                  <div className="text-sm text-muted">{TYPE_MANDAT[m.type_mandat] ?? m.type_mandat}{m.territoire_libelle ? ` — ${m.territoire_libelle}` : ""}{m.niveau === "gouvernement" ? ` — ${m.libelle}` : ""}</div>
                </div>
                <div className="flex flex-wrap gap-1">
                  {m.en_cours === 1 && <span className="chip text-ok border-ok/40">En cours</span>}
                  {m.est_cumul_mandat === 1 && <span className="chip text-warn border-warn/50">Cumul · {num(m.jours_en_cumul)} j</span>}
                  {vue === "B" && <IndemniteChip m={m} />}
                </div>
              </button>
              {ouvert === m.id_mandat && (
                <div className="mt-3 space-y-2 border-t border-line pt-3 text-sm">
                  {m.cause_fin && <p><span className="label">Fin : </span>{m.cause_fin}</p>}
                  {m.population_reference !== null && <p><span className="label">Population de référence : </span>{num(m.population_reference)} hab. (INSEE, geo.api.gouv.fr)</p>}
                  {m.est_cumul_mandat === 1 && (
                    <p><span className="label">Chevauchements : </span>{parseJson<string[]>(m.mandats_concurrents, []).map((id) => {
                      const c = byId.get(id); return c ? `${TYPE_MANDAT[c.type_mandat] ?? c.type_mandat} (${dateFr(c.date_debut)})` : id;
                    }).join(" · ")}</p>
                  )}
                  {m.est_cumul_mandat === 1 && m.niveau === "local" && plafond && (
                    <p className="text-xs text-muted">Plafonnement légal : pour un député, les indemnités locales sont plafonnées à {eur(plafond.plafond_indemnites_locales_mensuel, true)} brut/mois
                      (ord. 58-1210, art. 4 — <a className="text-fact underline" href={plafond.source_url} target="_blank" rel="noreferrer noopener">AN</a>).</p>
                  )}
                  {m.remuneration_declaree && <RemunerationDeclaree texte={m.remuneration_declaree} />}
                  {m.source.startsWith("HATVP") && <p className="text-xs text-muted">Mandat déclaré par l'élu(e) dans une déclaration publiée par la HATVP.</p>}
                  {vue === "B" && <DetailVueB m={m} />}
                  <div className="flex flex-wrap gap-2">
                    <SourceBadge preuve={{ titre: "Mandat", source: `Jeu de données ${m.source}`, url: m.source_url,
                      formule: `début ${m.date_debut} · fin ${m.date_fin ?? "en cours"}`, note: m.niveau === "national" && m.type_mandat === "DEPUTE" ? "Début effectif = date de prise de fonction (remplaçants)." : null }} />
                    {m.bareme_reference_url && vue === "A" && (
                      <a className="chip text-fact border-fact/40" href={m.bareme_reference_url} target="_blank" rel="noreferrer noopener">Texte du barème ↗</a>
                    )}
                  </div>
                </div>
              )}
            </div>
          </li>
        ))}
      </ol>
      {mandats.length === 0 && <p className="text-sm text-muted">Aucun mandat daté pour ces filtres.</p>}
      {sansDates.length > 0 && (
        <section className="mt-4">
          <h3 className="font-semibold">Autres mandats (dates non publiées par la source)</h3>
          <p className="text-xs text-muted">Liste des mandats locaux publiée par le Sénat (data.senat.fr) sans dates : affichés, mais exclus des calculs.</p>
          <ul className="mt-2 grid gap-2 sm:grid-cols-2">
            {sansDates.map((m) => (
              <li key={m.id_mandat} className="card p-2 text-sm">
                <span className="font-medium">{m.fonction ?? m.libelle}</span> {m.territoire_libelle}
                {m.en_cours === 1 && <span className="chip ml-1 text-ok border-ok/40">en cours</span>}
                <a className="ml-1 text-xs text-fact underline" href={m.source_url} target="_blank" rel="noreferrer noopener">source</a>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function IndemniteChip({ m }: { m: Mandat }) {
  if (m.indemnite_statut === "NON_APPLICABLE") return null;
  if (m.indemnite_mensuelle_estimee === null) return <span className="chip text-warn border-warn/50">Barème non disponible</span>;
  return <span className="chip text-sim border-sim/40">≈ {eur(m.indemnite_mensuelle_estimee)}/mois brut</span>;
}

function DetailVueB({ m }: { m: Mandat }) {
  const statutTxt: Record<string, string> = {
    ESTIMEE: "Estimé sur toute la période",
    PARTIELLE: `Barème inconnu sur ${num(m.jours_sans_bareme)} jours : cumul non calculé`,
    NON_DISPONIBLE: "Barème non disponible (ex. conseiller municipal < 100 000 hab., taux 2025 non intégrés)",
    NON_APPLICABLE: "Pas de barème pour ce type de mandat",
  };
  return (
    <div className="rounded-lg border border-sim/40 bg-sim/5 p-2 text-xs">
      <div className="font-semibold text-sim">Vue B — estimation au barème légal</div>
      <p>{statutTxt[m.indemnite_statut ?? ""] ?? m.indemnite_statut}</p>
      {m.cumul_periode_estime !== null && <p>Cumul brut sur la période : <strong>{eur(m.cumul_periode_estime)}</strong>{m.ecretement_estime ? ` (écrêtement ${eur(m.ecretement_estime)})` : ""}</p>}
      {segments(m).length > 0 && m.cumul_periode_estime !== null && (
        <CalculationBreakdown estimation lignes={lignesMandat(m)} liens={[{ libelle: "Texte du barème", url: m.bareme_reference_url }]}
          note={m.ecretement_estime ? "Écrêtement : un parlementaire ne peut cumuler ses indemnités locales au-delà de 0,5 × l'indemnité de base (ord. 58-1210, art. 4) ; la part dépassant le plafond est retirée au prorata des indemnités locales." : "Mois moyen = 30,44 jours."} />
      )}
      {m.bareme_confiance && <p className="text-muted">Barème « {m.bareme_cle} » — confiance : {m.bareme_confiance}</p>}
    </div>
  );
}

function RemunerationDeclaree({ texte }: { texte: string }) {
  const [nature, ...rest] = texte.split(" ");
  const paires = (rest.length ? rest.join(" ") : nature).split("|").map((x) => x.split(":"));
  return (
    <div className="rounded-lg border border-fact/30 bg-fact/5 p-2 text-xs">
      <div className="font-semibold text-fact">Rémunération déclarée à la HATVP{rest.length && nature ? ` (${nature.toLowerCase()})` : ""} — fait, Vue A</div>
      <div className="mt-1 flex flex-wrap gap-x-3">{paires.map(([a, v]) => <span key={a} className="tabular-nums">{a} : {eur(Number(v))}</span>)}</div>
    </div>
  );
}
