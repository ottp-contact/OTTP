export type Statut =
  | "DISPONIBLE"
  | "NON_PUBLIEE_OU_EN_COURS"
  | "NON_APPLICABLE"
  | "DONNEES_INSUFFISANTES"
  | "SOURCE_INDISPONIBLE"
  | "AUCUN_ACTE_RECENSE";

export interface StatutSource {
  statut: Statut;
  date_donnee: string | null;
  message_transparence: string;
  url_source: string | null;
  details?: Record<string, unknown>;
}

export type SourceKey = "an_fiche" | "rne" | "an_scrutins" | "hatvp_declaration" | "retraite_estimation" | "actes_officiels";
export type StatutSources = Partial<Record<SourceKey, StatutSource>>;

export interface Manifest {
  name: string;
  schema_version: number;
  version: string;
  generated_at: string;
  size_bytes: number;
  sha256: string;
  counts: Record<string, number>;
  statut_sources: Record<SourceKey, Record<string, number>>;
  integrity_note: string;
  validation?: Record<string, unknown>;
}

export type Institution = "AN" | "SENAT" | "PE" | "GOUV";

export interface DeputeSummary {
  id: string;
  institutions: Institution[];
  enExercice: boolean;
  statutExercice: string;
  fonctionActuelle: string;
  chambre: Institution | null;
  urls: Partial<Record<Institution | "HATVP", string>>;
  civilite: string;
  nom: string;
  prenom: string;
  dateNaissance: string | null;
  departement: string | null;
  circonscription: string | null;
  groupe: string | null;
  groupeAbrege: string | null;
  statuts: StatutSources;
  urlAN: string;
  urlHatvp: string | null;
  debutMandatCourant: string | null;
  premierMandat: string | null;
  cumul: boolean;
  mandatsLocauxEnCours: number;
  tauxParticipation: number | null;
  indemnitesBrut: number | null;
  indemnitesIncompletes: number;
  entitesHatvp: string[];
}

export interface Mandat {
  id_mandat: string;
  type_mandat: string;
  niveau: string;
  est_parlementaire: number;
  fonction: string | null;
  fonction_cle: string | null;
  libelle: string;
  territoire_code: string | null;
  territoire_libelle: string | null;
  population_reference: number | null;
  legislature: string | null;
  date_debut: string | null;
  date_fin: string | null;
  en_cours: number;
  dates_connues: number;
  detail_calcul: string | null;
  remuneration_declaree: string | null;
  cause_fin: string | null;
  source: string;
  source_url: string;
  est_cumul_mandat: number;
  mandats_concurrents: string | null;
  jours_en_cumul: number;
  bareme_cle: string | null;
  bareme_reference: string | null;
  bareme_reference_url: string | null;
  bareme_confiance: string | null;
  duree_jours: number | null;
  indemnite_mensuelle_estimee: number | null;
  cumul_periode_estime: number | null;
  ecretement_estime: number | null;
  jours_sans_bareme: number;
  indemnite_statut: string | null;
}

export interface Moyen {
  categorie: string;
  indicateur: string;
  valeur: number | null;
  unite: string | null;
  statut: string;
  note: string | null;
  periode_debut: string | null;
  periode_fin: string | null;
  source: string;
  source_url: string;
}

export interface HatvpDeclaration {
  id_declaration: string;
  type_declaration: string;
  libelle_type: string | null;
  type_mandat_hatvp: string | null;
  mandat_concerne: string | null;
  date_depot: string | null;
  date_publication: string | null;
  rang_chronologique: number;
  est_derniere: number;
  nb_items: number;
  resume_bullet_points: string | null;
  url_fiche_hatvp: string;
  url_document: string | null;
  source_url: string;
}

export interface HatvpItem {
  id_item: string;
  id_declaration: string;
  rubrique: string;
  description: string | null;
  organisme: string | null;
  date_debut: string | null;
  date_fin: string | null;
  montant: number | null;
  montant_annee: number | null;
  montant_nature: string | null;
  montant_statut: string;
}

export interface Acte {
  id_acte: string;
  nature: string;
  numero: string;
  type_acte: string;
  relation: string;
  date_acte: string;
  titre: string;
  solution: string | null;
  ecli: string | null;
  url_officielle: string;
}

export interface Retraite {
  regime: string;
  statut: string;
  annees_validees: number | null;
  date_ouverture_droits: string | null;
  age_ouverture_mois: number | null;
  pension_brute_mensuelle_estimee: number | null;
  ecretement_mensuel_estime: number | null;
  hypotheses_json: string | null;
  limites: string | null;
  bareme_reference: string | null;
  source_url: string | null;
}

export interface Alerte {
  cible_id: string;
  cible_libelle: string | null;
  date_debut: string | null;
  date_fin: string | null;
  details_json: string | null;
  source_url: string | null;
  territoire_libelle: string | null;
}

export interface GraphLink {
  source: string;
  target: string;
  via: string | null;
  type: string;
  source_url: string;
}

export interface Profile {
  summary: DeputeSummary;
  personne: Record<string, unknown>;
  mandats: Mandat[];
  moyens: Moyen[];
  declarations: HatvpDeclaration[];
  items: HatvpItem[];
  actes: Acte[];
  retraite: Retraite[];
  alertes: Alerte[];
  liens: GraphLink[];
  suppleants: { cible_id: string; source_url: string }[];
  noms: Map<string, { id_personne: string; nom: string; prenom: string; groupe_politique_abrege: string | null }>;
}

// --- configurations (sous-ensemble utilisé) ---
export interface Reference { titre: string; url: string }
export interface Baremes {
  meta: { version: string; date_verification?: string };
  references_legales: Record<string, Reference>;
  parlementaires: {
    indemnite_parlementaire: { periodes: { date_debut: string; base_brut: number; residence_brut: number; fonction_brut: number; total_brut: number; net_mensuel?: number; taux_net_indicatif: number; confiance: string; source_url?: string; retenues?: Record<string, number> }[] };
    plafond_cumul_indemnitaire: { controle_officiel?: { plafond_indemnites_locales_mensuel: number; source_url: string } };
    moyens: {
      dotation_fonctionnement_parlementaire: { date_debut: string; montant_mensuel: number; source_url: string; note?: string }[];
      credit_collaborateurs: { date_debut: string; montant_mensuel: number; source_url: string; note?: string }[];
      dotation_hebergement_paris_max?: { montant_mensuel: number; source_url: string };
    };
  };
  retraite: {
    age_legal_fr: { source_url: string; table: { ne_avant: string | null; age_mois: number }[] };
    assemblee_nationale: { source_url: string; regle: string };
    parlement_europeen: { source_url: string };
    ircantec: { source_url: string };
  };
  verifications?: { objet: string; url: string; date: string; resultat: string }[];
}
export interface CoutVie {
  meta: { sources: Record<string, Reference>; avertissement: string };
  logement: {
    surface_reference_m2: Record<string, number>;
    zones: Record<string, { loyer_median_eur_m2: number; prix_median_achat_eur_m2: number; source: string; confiance: string }>;
    credit_immobilier_reference: { taux_annuel_pct: number; duree_annees: number; apport_pct: number };
    statut_verification?: string;
  };
  panier_consommation_courante: { postes: Record<string, { personne_seule: number; couple: number }>; statut_verification?: string; source: string };
  references_revenus: {
    salaire_net_median_mensuel_prive_eqtp: { valeur: number; annee: number; source_url: string };
    smic_net_mensuel_35h: { valeur: number; date_debut: string; source_url: string }[];
  };
}

export interface ReferentielSmic {
  id: string; nom: string; badge: string; date_verification: string; description: string;
  smic: { periodes: { date_debut: string; horaire_brut: number; mensuel_brut: number; mensuel_net: number; reference: string; source_url: string; source_net_url?: string; note?: string; confiance: string }[]; page_service_public: string };
  carriere: { duree_complete_annees: number; trimestres_requis: number; age_depart: number; generation: string; source_url: string; hypotheses: string[] };
  regime_general: { regle: string; taux_plein_pct: number; pass_annuel_2026: number; source_url: string; pass_source_url: string; note: string };
  agirc_arrco: { regle: string; taux_cotisation_tranche1_pct: number; taux_appel_pct: number; valeur_achat_point_2026: number;
    valeur_service_point: { date_debut: string; valeur: number; confiance: string; note?: string }[]; source_url: string; source_achat_url: string; source_service_url: string; source_cotisation_url: string };
  limites: string[];
}
