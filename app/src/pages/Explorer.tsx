import { useDeferredValue, useMemo, useState } from "react";
import { useSnapshot } from "../App";
import { StatusDot } from "../components/Badges";
import { anneesDepuis, ageAns, pct } from "../lib/format";
import { presidenceDeSeance } from "../lib/calc";
import type { DeputeSummary, Institution } from "../lib/types";

type Tri = "alpha" | "anciennete" | "assiduite" | "indemnites";
type HatvpFiltre = "tous" | "publiee" | "attente";
type CumulFiltre = "tous" | "oui" | "non";
type InstFiltre = "tous" | Institution;
type ExerciceFiltre = "tous" | "exercice" | "ancien";
const INST_LIB: Record<Institution, string> = { AN: "Assemblée nationale", SENAT: "Sénat", PE: "Parlement européen", GOUV: "Gouvernement" };

const norm = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

function circoTexte(d: DeputeSummary): string {
  if (!d.circonscription) return d.departement ?? "";
  const [, n] = d.circonscription.split("-");
  return `${d.departement ?? ""} · ${n}${n === "1" ? "re" : "e"} circ.`;
}

export default function Explorer() {
  const { deputes } = useSnapshot();
  const [q, setQ] = useState("");
  const dq = useDeferredValue(q);
  const [groupe, setGroupe] = useState("tous");
  const [inst, setInst] = useState<InstFiltre>("tous");
  const [exercice, setExercice] = useState<ExerciceFiltre>("exercice");
  const [hatvp, setHatvp] = useState<HatvpFiltre>("tous");
  const [cumul, setCumul] = useState<CumulFiltre>("tous");
  const [assMin, setAssMin] = useState(0);
  const [assMax, setAssMax] = useState(100);
  const [inclureSansTaux, setInclureSansTaux] = useState(true);
  const [tri, setTri] = useState<Tri>("alpha");
  const [limite, setLimite] = useState(60);

  const index = useMemo(() => new Map(deputes.map((d) => [d.id, norm(
    [d.prenom, d.nom, d.departement, d.circonscription, circoTexte(d), d.groupe, d.groupeAbrege, ...d.entitesHatvp].join(" "),
  )])), [deputes]);
  const groupes = useMemo(() => {
    const m = new Map<string, number>();
    deputes.forEach((d) => d.groupe && m.set(d.groupe, (m.get(d.groupe) ?? 0) + 1));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [deputes]);

  const resultats = useMemo(() => {
    const termes = norm(dq).split(/\s+/).filter(Boolean);
    const filtre = deputes.filter((d) => {
      const idx = index.get(d.id)!;
      if (termes.some((t) => !idx.includes(t))) return false;
      if (inst !== "tous" && !d.institutions.includes(inst)) return false;
      if (exercice === "exercice" && !d.enExercice) return false;
      if (exercice === "ancien" && d.enExercice) return false;
      if (groupe !== "tous" && d.groupe !== groupe) return false;
      const hs = d.statuts.hatvp_declaration?.statut;
      if (hatvp === "publiee" && hs !== "DISPONIBLE") return false;
      if (hatvp === "attente" && hs !== "NON_PUBLIEE_OU_EN_COURS") return false;
      if (cumul === "oui" && !d.cumul) return false;
      if (cumul === "non" && d.cumul) return false;
      if (d.tauxParticipation === null) return inclureSansTaux;
      return d.tauxParticipation >= assMin && d.tauxParticipation <= assMax;
    });
    const nullsLast = (a: number | null, b: number | null, desc = true) =>
      a === null ? 1 : b === null ? -1 : desc ? b - a : a - b;
    const sorted = [...filtre];
    if (tri === "alpha") sorted.sort((a, b) => a.nom.localeCompare(b.nom, "fr") || a.prenom.localeCompare(b.prenom, "fr"));
    if (tri === "anciennete") sorted.sort((a, b) => nullsLast(anneesDepuis(a.premierMandat), anneesDepuis(b.premierMandat)));
    if (tri === "assiduite") sorted.sort((a, b) => nullsLast(a.tauxParticipation, b.tauxParticipation));
    if (tri === "indemnites") sorted.sort((a, b) => nullsLast(a.indemnitesBrut, b.indemnitesBrut));
    return sorted;
  }, [deputes, index, dq, inst, exercice, groupe, hatvp, cumul, assMin, assMax, inclureSansTaux, tri]);

  const reset = () => { setQ(""); setInst("tous"); setExercice("tous"); setGroupe("tous"); setHatvp("tous"); setCumul("tous"); setAssMin(0); setAssMax(100); setInclureSansTaux(true); setTri("alpha"); };

  return (
    <div>
      <section className="mb-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Explorateur des personnalités politiques</h1>
          <a className="btn" href="#/reference/smic">Comparer avec le SMIC</a>
        </div>
        <p className="mt-1 text-sm text-muted">{deputes.length.toLocaleString("fr-FR")} personnalités — Assemblée nationale, Sénat, Parlement européen, Gouvernement —
          en exercice ({deputes.filter((d) => d.enExercice).length.toLocaleString("fr-FR")}) et anciennes, uniquement à partir de l'Open Data officiel.</p>
        <div className="mt-3 flex flex-wrap gap-1" role="group" aria-label="Institution">
          {(["tous", "AN", "SENAT", "PE", "GOUV"] as InstFiltre[]).map((i) => (
            <button key={i} aria-pressed={inst === i} onClick={() => { setInst(i); setLimite(60); }}
              className={`chip px-3 py-1 text-sm ${inst === i ? "border-fact bg-fact text-white" : ""}`}>
              {i === "tous" ? "Tous" : INST_LIB[i]} <span className="opacity-70">{i === "tous" ? deputes.length : deputes.filter((d) => d.institutions.includes(i)).length}</span>
            </button>
          ))}
        </div>
      </section>

      <section className="card mb-4 p-3 sm:p-4" aria-label="Recherche et filtres">
        <label className="sr-only" htmlFor="q">Recherche</label>
        <input id="q" className="input text-base" type="search" autoComplete="off" value={q} onChange={(e) => { setQ(e.target.value); setLimite(60); }}
          placeholder="Nom, circonscription, département, groupe, entité déclarée à la HATVP…" />
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-7">
          <label className="col-span-2 text-xs sm:col-span-1 lg:col-span-2">
            <span className="label">Groupe politique</span>
            <select className="input mt-1" value={groupe} onChange={(e) => setGroupe(e.target.value)}>
              <option value="tous">Tous les groupes</option>
              {groupes.map(([g, n]) => <option key={g} value={g}>{g} ({n})</option>)}
            </select>
          </label>
          <label className="text-xs">
            <span className="label">Mandat</span>
            <select className="input mt-1" value={exercice} onChange={(e) => setExercice(e.target.value as ExerciceFiltre)}>
              <option value="tous">Tous</option><option value="exercice">En exercice</option><option value="ancien">Ancien mandat</option>
            </select>
          </label>
          <label className="text-xs">
            <span className="label">Statut HATVP</span>
            <select className="input mt-1" value={hatvp} onChange={(e) => setHatvp(e.target.value as HatvpFiltre)}>
              <option value="tous">Tous</option><option value="publiee">Publiée</option><option value="attente">En attente</option>
            </select>
          </label>
          <label className="text-xs">
            <span className="label">Cumul de mandats</span>
            <select className="input mt-1" value={cumul} onChange={(e) => setCumul(e.target.value as CumulFiltre)}>
              <option value="tous">Indifférent</option><option value="oui">Avec cumul</option><option value="non">Sans cumul</option>
            </select>
          </label>
          <label className="text-xs">
            <span className="label">Tri</span>
            <select className="input mt-1" value={tri} onChange={(e) => setTri(e.target.value as Tri)}>
              <option value="alpha">Ordre alphabétique</option>
              <option value="anciennete">Ancienneté politique</option>
              <option value="assiduite">Assiduité aux scrutins</option>
              <option value="indemnites">Indemnités cumulées (estim.)</option>
            </select>
          </label>
          <fieldset className="col-span-2 text-xs sm:col-span-3 lg:col-span-1">
            <legend className="label">Assiduité (%)</legend>
            <div className="mt-1 flex items-center gap-1">
              <input aria-label="Assiduité minimale" className="input px-2" type="number" min={0} max={100} value={assMin} onChange={(e) => setAssMin(Math.min(Number(e.target.value), assMax))} />
              <span>–</span>
              <input aria-label="Assiduité maximale" className="input px-2" type="number" min={0} max={100} value={assMax} onChange={(e) => setAssMax(Math.max(Number(e.target.value), assMin))} />
            </div>
          </fieldset>
        </div>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs">
          <label className="flex items-center gap-2"><input type="checkbox" checked={inclureSansTaux} onChange={(e) => setInclureSansTaux(e.target.checked)} />
            Inclure les élus sans taux calculable (données insuffisantes)</label>
          <span className="text-muted" aria-live="polite">{resultats.length} résultat{resultats.length > 1 ? "s" : ""} · <button className="underline" onClick={reset}>réinitialiser</button></span>
        </div>
      </section>

      <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {resultats.slice(0, limite).map((d) => <DeputeCard key={d.id} d={d} tri={tri} />)}
      </ul>
      {resultats.length > limite && (
        <div className="mt-4 text-center"><button className="btn" onClick={() => setLimite(limite + 120)}>Afficher plus ({resultats.length - limite} restants)</button></div>
      )}
      {resultats.length === 0 && <p className="card p-6 text-center text-sm text-muted">Aucun député ne correspond à ces critères.</p>}
      <p className="mt-4 text-xs text-muted">* Ancienneté depuis le premier mandat visible en Open Data (historique AN depuis 1997, mandats locaux en cours).
        Le tri « Indemnités cumulées » utilise une estimation au barème légal (Vue B) ; les élus sans estimation sont placés en fin de liste.</p>
    </div>
  );
}

function DeputeCard({ d, tri }: { d: DeputeSummary; tri: Tri }) {
  const anc = anneesDepuis(d.premierMandat);
  const age = ageAns(d.dateNaissance);
  const sc = d.statuts.an_scrutins;
  return (
    <li>
      <a href={`#/personne/${encodeURIComponent(d.id)}`} className="card block h-full p-4 no-underline transition hover:border-fact focus:border-fact">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h2 className="truncate text-base font-semibold text-ink">{d.prenom} {d.nom}</h2>
            <p className="truncate text-xs text-muted">{d.fonctionActuelle}{age !== null ? ` · ${age} ans` : ""}</p>
            <p className="truncate text-xs text-muted">{d.enExercice && d.chambre === "AN" ? circoTexte(d) : d.institutions.map((i) => INST_LIB[i]).join(" · ")}</p>
          </div>
          <div className="flex shrink-0 flex-col items-end gap-1">
            <span className={`chip ${d.enExercice ? "border-ok/50 text-ok" : "text-muted"}`}>{d.enExercice ? "En exercice" : "Ancien mandat"}</span>
            {d.groupeAbrege && <span className="chip" title={d.groupe ?? ""}>{d.groupeAbrege}</span>}
          </div>
        </div>
        <dl className="mt-3 grid grid-cols-3 gap-2 text-center">
          <div className={`rounded-lg bg-paper p-2 ${tri === "assiduite" ? "ring-1 ring-fact" : ""}`}>
            <dt className="text-[10px] uppercase text-muted">Scrutins</dt>
            <dd className="text-sm font-semibold tabular-nums">
              {d.tauxParticipation !== null ? pct(d.tauxParticipation)
                : sc?.statut === "NON_APPLICABLE" ? <span className="text-xs font-normal text-muted" title={sc.message_transparence}>n/a</span>
                : <span className="text-xs text-warn" title={sc?.message_transparence}>insuffisant</span>}
              {presidenceDeSeance(sc?.message_transparence) && <span className="block text-[10px] font-normal text-warn">présidence : non-votant</span>}
            </dd>
          </div>
          <div className={`rounded-lg bg-paper p-2 ${tri === "anciennete" ? "ring-1 ring-fact" : ""}`}>
            <dt className="text-[10px] uppercase text-muted">Ancienneté*</dt>
            <dd className="text-sm font-semibold tabular-nums">{anc !== null ? `${Math.floor(anc)} an${anc >= 2 ? "s" : ""}` : "—"}</dd>
          </div>
          <div className="rounded-lg bg-paper p-2">
            <dt className="text-[10px] uppercase text-muted">Cumul</dt>
            <dd className={`text-sm font-semibold ${d.cumul ? "text-warn" : ""}`}>{d.cumul ? "Oui" : "Non"}</dd>
          </div>
        </dl>
        <div className="mt-3 flex flex-wrap gap-1">
          <StatusDot statut={d.statuts.hatvp_declaration?.statut} label="HATVP" />
          <StatusDot statut={d.statuts.rne?.statut} label="RNE" />
          <StatusDot statut={d.statuts.an_scrutins?.statut} label="Scrutins" />
          <StatusDot statut={d.statuts.actes_officiels?.statut} label="Actes" />
        </div>
      </a>
    </li>
  );
}
