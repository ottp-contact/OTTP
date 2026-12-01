import { useMemo, useState } from "react";
import { useSnapshot } from "../../App";
import { dateFr, eur, num, pct } from "../../lib/format";
import { parseJson } from "../../lib/db";
import { coutParParticipation, val } from "../../lib/calc";
import type { Profile } from "../../lib/types";
import { SourceBadge } from "../Badges";

export default function TabAudit({ profile }: { profile: Profile }) {
  const { snapshot } = useSnapshot();
  const cpp = coutParParticipation(profile, snapshot.baremes);
  const cumuls = profile.mandats.filter((m) => m.est_cumul_mandat === 1);
  const exprime = profile.moyens.find((m) => m.indicateur === "taux_vote_exprime");
  const deleg = val(profile, "par_delegation");
  const part = val(profile, "participations");

  return (
    <div className="space-y-5">
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <div className="card p-3">
          <div className="label">Ratio coût / présence</div>
          {cpp.valeur !== null ? <div className="text-xl font-semibold tabular-nums">{eur(cpp.valeur)} <span className="text-xs font-normal text-muted">brut par participation</span></div>
            : <p className="text-sm text-warn">Non calculable (aucune participation ou période trop courte).</p>}
          <SourceBadge preuve={{ titre: "Ratio coût / présence", valeur: eur(cpp.valeur),
            formule: `indemnité brute mensuelle × ${cpp.mois.toFixed(1)} mois de mandat ÷ ${num(cpp.participations) ?? "?"} participations aux scrutins publics`,
            source: "Barème AN (fiche n° 7) et scrutins publics AN (Open Data).", url: snapshot.baremes.references_legales.FICHE_AN_7?.url,
            note: "Indicateur arithmétique sur données officielles. Les scrutins publics ne représentent qu'une partie du travail parlementaire (commissions, circonscription non mesurées)." }} />
        </div>
        <div className="card p-3">
          <div className="label">Votes exprimés / délégations</div>
          <div className="text-xl font-semibold tabular-nums">{exprime?.valeur !== null && exprime?.valeur !== undefined ? pct(exprime.valeur) : <span className="text-sm text-warn">insuffisant</span>}</div>
          <p className="text-xs text-muted">Pour, contre ou abstention. {deleg !== null && part ? `${num(deleg)} vote(s) par délégation sur ${num(part)} (${pct((deleg / part) * 100)}).` : ""}</p>
          <SourceBadge preuve={{ titre: "Votes exprimés", valeur: pct(exprime?.valeur), formule: "(pour + contre + abstention) / scrutins tenus", source: "Scrutins publics AN", url: exprime?.source_url, note: exprime?.note }} />
        </div>
        <div className="card p-3">
          <div className="label">Mandats en cumul</div>
          <div className="text-xl font-semibold tabular-nums">{cumuls.length}</div>
          <p className="text-xs text-muted">Chevauchement de plus de 35 jours entre mandats de natures différentes.</p>
        </div>
      </section>

      <section>
        <h2 className="mb-2 text-lg font-semibold">Alertes à vérifier</h2>
        {profile.alertes.length === 0 ? <p className="card p-3 text-sm text-muted">Aucune alerte d'incompatibilité potentielle détectée.</p> : (
          <ul className="space-y-2">
            {profile.alertes.map((a) => {
              const det = parseJson<{ jours?: number; regle?: string }>(a.details_json, {});
              return (
                <li key={a.cible_id + a.date_debut} className="card border-warn/60 p-3 text-sm">
                  <div className="font-semibold text-warn">Incompatibilité potentielle — à vérifier</div>
                  <p>Fonction exécutive locale « {a.cible_libelle} »{a.territoire_libelle ? ` (${a.territoire_libelle})` : ""} concomitante au mandat parlementaire
                    du {dateFr(a.date_debut)} au {dateFr(a.date_fin)} ({num(det.jours ?? null)} jours).</p>
                  <p className="mt-1 text-xs text-muted">Règle : {det.regle}. Signal d'audit, pas un fait établi : le code électoral prévoit un délai d'option et les sources (AN, RNE) peuvent être mises à jour à des dates différentes.</p>
                  {a.source_url && <a className="text-xs text-fact underline" href={a.source_url} target="_blank" rel="noreferrer noopener">Ligne RNE source ↗</a>}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <EgoGraph profile={profile} />
    </div>
  );
}

// ---------------------------------------------------------------------------
type NodeT = { id: string; label: string; kind: "self" | "personne" | "groupe" | "suppleant"; href?: string };
type EdgeT = { a: string; b: string; type: string; via?: string | null; url?: string };
const EDGE_STYLE: Record<string, { color: string; label: string }> = {
  meme_territoire_mandat_local: { color: "rgb(5 150 105)", label: "Même territoire de mandat local (RNE)" },
  meme_organisme_declare_hatvp: { color: "rgb(var(--sim))", label: "Même organisme déclaré (HATVP)" },
  membre_groupe: { color: "rgb(var(--fact))", label: "Groupe politique (AN)" },
  suppleant: { color: "rgb(var(--muted))", label: "Suppléant(e) (AN)" },
};

function EgoGraph({ profile }: { profile: Profile }) {
  const id = profile.summary.id;
  const [hover, setHover] = useState<string | null>(null);
  const { nodes, edges } = useMemo(() => {
    const nodes = new Map<string, NodeT>();
    const edges: EdgeT[] = [];
    nodes.set(id, { id, label: `${profile.summary.prenom} ${profile.summary.nom}`, kind: "self" });
    if (profile.summary.groupeAbrege) {
      const g = "GP:" + profile.summary.groupeAbrege;
      nodes.set(g, { id: g, label: profile.summary.groupeAbrege, kind: "groupe" });
      edges.push({ a: id, b: g, type: "membre_groupe", url: profile.summary.urlAN });
    }
    profile.suppleants.forEach((s) => {
      const n = "SUP:" + s.cible_id;
      const p = profile.noms.get("AN:" + s.cible_id);
      nodes.set(n, { id: n, label: p ? `${p.prenom} ${p.nom}` : `Suppléant ${s.cible_id}`, kind: "suppleant", href: s.source_url });
      edges.push({ a: id, b: n, type: "suppleant", url: s.source_url });
    });
    profile.liens.slice(0, 60).forEach((l) => {
      const other = l.source === id ? l.target : l.source;
      const p = profile.noms.get(other);
      if (!nodes.has(other)) nodes.set(other, { id: other, label: p ? `${p.prenom} ${p.nom}` : other, kind: "personne", href: `#/depute/${encodeURIComponent(other)}` });
      edges.push({ a: id, b: other, type: l.type, via: l.via, url: l.source_url });
    });
    return { nodes: [...nodes.values()], edges };
  }, [profile, id]);

  const W = 640, H = 420, cx = W / 2, cy = H / 2;
  const autres = nodes.filter((n) => n.kind !== "self");
  const pos = new Map<string, { x: number; y: number }>([[id, { x: cx, y: cy }]]);
  autres.forEach((n, i) => {
    const ang = (2 * Math.PI * i) / Math.max(1, autres.length) - Math.PI / 2;
    const r = n.kind === "groupe" || n.kind === "suppleant" ? 95 : 170;
    pos.set(n.id, { x: cx + r * Math.cos(ang), y: cy + r * Math.sin(ang) * 0.85 });
  });
  const surligne = (e: EdgeT) => hover === null || e.b === hover;
  const typesPresents = [...new Set(edges.map((e) => e.type))];

  return (
    <section>
      <h2 className="mb-1 text-lg font-semibold">Réseau factuel</h2>
      <p className="mb-2 text-xs text-muted">Un lien signale un fait public partagé (même groupe, même territoire de mandat local en cours, même organisme déclaré à la HATVP).
        Il ne qualifie aucune relation personnelle ni aucun conflit d'intérêts. Les organismes partagés par plus de 8 députés et les participations en bourse ne créent pas de lien.</p>
      {edges.length <= 1 && profile.liens.length === 0 && <p className="mb-2 text-sm text-muted">Aucun territoire ni organisme déclaré en commun avec un autre député.</p>}
      <div className="card overflow-hidden">
        <svg viewBox={`0 0 ${W} ${H}`} className="mx-auto h-auto max-h-[440px] w-full" role="img" aria-label="Graphe des liens factuels">
          {edges.map((e, i) => {
            const a = pos.get(e.a)!, b = pos.get(e.b)!;
            return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={EDGE_STYLE[e.type]?.color ?? "gray"}
              strokeWidth={surligne(e) ? 2 : 1} opacity={surligne(e) ? 0.9 : 0.15} />;
          })}
          {nodes.map((n) => {
            const p = pos.get(n.id)!;
            const r = n.kind === "self" ? 16 : n.kind === "personne" ? 7 : 10;
            const fill = n.kind === "self" ? "rgb(var(--fact))" : n.kind === "groupe" ? "rgb(var(--panel))" : n.kind === "suppleant" ? "rgb(var(--muted))" : "rgb(var(--ink))";
            const lien = edges.find((e) => e.b === n.id);
            const content = (
              <g onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(n.id)} onBlur={() => setHover(null)}
                opacity={hover === null || hover === n.id || n.kind === "self" ? 1 : 0.35} className="cursor-pointer">
                <circle cx={p.x} cy={p.y} r={r} fill={fill} stroke="rgb(var(--ink))" strokeWidth={n.kind === "groupe" ? 2 : 0} />
                <text x={p.x} y={p.y + r + 11} textAnchor="middle" fontSize={n.kind === "self" ? 12 : 10} fill="rgb(var(--ink))">
                  {n.label.length > 22 ? n.label.slice(0, 21) + "…" : n.label}
                </text>
                <title>{n.label}{lien?.via ? ` — via ${lien.via}` : ""}</title>
              </g>
            );
            return n.href && n.kind === "personne"
              ? <a key={n.id} href={n.href} aria-label={`${n.label}${lien?.via ? `, lien : ${lien.via}` : ""}`}>{content}</a>
              : <g key={n.id}>{content}</g>;
          })}
        </svg>
      </div>
      <div className="mt-2 flex flex-wrap gap-3 text-xs">
        {typesPresents.map((t) => (
          <span key={t} className="flex items-center gap-1"><span className="inline-block h-0.5 w-5" style={{ background: EDGE_STYLE[t]?.color }} />{EDGE_STYLE[t]?.label ?? t}</span>
        ))}
      </div>
      {profile.liens.length > 0 && (
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer">Liste des liens ({profile.liens.length})</summary>
          <ul className="mt-2 space-y-1 text-xs">
            {profile.liens.map((l, i) => {
              const other = l.source === id ? l.target : l.source; const p = profile.noms.get(other);
              return <li key={i}><a className="text-fact underline" href={`#/depute/${encodeURIComponent(other)}`}>{p ? `${p.prenom} ${p.nom}` : other}</a> — {EDGE_STYLE[l.type]?.label ?? l.type} : {l.via}
                {" "}<a className="text-muted underline" href={l.source_url} target="_blank" rel="noreferrer noopener">source ↗</a></li>;
            })}
          </ul>
        </details>
      )}
    </section>
  );
}
