"""Utilitaires partagés de l'ETL OTTP : chemins, cache HTTP, normalisation, dates."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import unicodedata
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent  # etl-python/
CONFIG_DIR = ROOT / "config"
CACHE_DIR = ROOT / "cache"
OUTPUT_DIR = ROOT / "output"
DB_PATH = OUTPUT_DIR / "observatoire.db"
MANIFEST_PATH = OUTPUT_DIR / "manifest.json"

USER_AGENT = "OTTP-ETL/0.1 (Observatoire open data; +https://data.gouv.fr)"
DEFAULT_TTL_HOURS = 24

# ---------------------------------------------------------------------------
# Sources officielles (liste fermée)
# ---------------------------------------------------------------------------
AN_BASE = "https://data.assemblee-nationale.fr/static/openData/repository/17/amo"
SOURCES = {
    "AN_AMO10": f"{AN_BASE}/deputes_actifs_mandats_actifs_organes/AMO10_deputes_actifs_mandats_actifs_organes.json.zip",
    "AN_AMO30": f"{AN_BASE}/tous_acteurs_mandats_organes_xi_legislature/AMO30_tous_acteurs_tous_mandats_tous_organes_historique.json.zip",
    "RNE_DATASET_API": "https://www.data.gouv.fr/api/1/datasets/repertoire-national-des-elus-1/",
    "RNE_DATASET_PAGE": "https://www.data.gouv.fr/fr/datasets/repertoire-national-des-elus-1/",
    "GEO_API": "https://geo.api.gouv.fr",
}

AN_FICHE_URL = "https://www.assemblee-nationale.fr/dyn/deputes/{uid}"

# Domaines autorisés pour toute URL « officielle » stockée dans la base.
OFFICIAL_DOMAINS = (
    "assemblee-nationale.fr",
    "senat.fr",
    "data.gouv.fr",
    "hatvp.fr",
    "legifrance.gouv.fr",
    "geo.api.gouv.fr",
    "insee.fr",
    "europarl.europa.eu",
    "info.gouv.fr",
    "ircantec.retraites.fr",
    "urssaf.fr",
    "economie.gouv.fr",
    "travail-emploi.gouv.fr",
    "conseil-constitutionnel.fr",
    "dila.gouv.fr",
    "collectivites-locales.gouv.fr",
    "eur-lex.europa.eu",
    "data.europarl.europa.eu",
)

log = logging.getLogger("ottp")


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )


def is_official_url(url: Optional[str]) -> bool:
    if not url:
        return False
    p = urlparse(url)
    if p.scheme != "https" or not p.netloc:
        return False
    host = p.netloc.lower()
    return any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS)


# ---------------------------------------------------------------------------
# Cache HTTP
# ---------------------------------------------------------------------------
_session: Optional[requests.Session] = None


def session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers["User-Agent"] = USER_AGENT
    return _session


def _cache_path(url: str, suffix: str = "") -> Path:
    h = hashlib.sha256(url.encode()).hexdigest()[:16]
    name = Path(urlparse(url).path).name or "index"
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:80]
    return CACHE_DIR / f"{h}_{name}{suffix}"


def fetch(url: str, *, ttl_hours: float = DEFAULT_TTL_HOURS, refresh: bool = False,
          retries: int = 3, timeout: int = 120) -> Path:
    """Télécharge `url` dans le cache local (sauf si une copie fraîche existe) et renvoie le chemin."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    dest = _cache_path(url)
    if dest.exists() and not refresh:
        age_h = (time.time() - dest.stat().st_mtime) / 3600
        if age_h < ttl_hours:
            log.debug("cache hit %s (%.1fh)", dest.name, age_h)
            return dest
    last_exc: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            log.info("GET %s", url)
            with session().get(url, stream=True, timeout=timeout) as r:
                r.raise_for_status()
                tmp = dest.with_suffix(dest.suffix + ".part")
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_content(1 << 20):
                        fh.write(chunk)
                tmp.replace(dest)
                meta = {"url": url, "last_modified": r.headers.get("Last-Modified"), "fetched_at": utc_now_iso()}
                Path(str(dest) + ".meta.json").write_text(json.dumps(meta), encoding="utf-8")
            return dest
        except requests.HTTPError as exc:
            last_exc = exc
            status = exc.response.status_code if exc.response is not None else None
            if status is not None and 400 <= status < 500 and status != 429:
                log.warning("échec définitif %s : HTTP %s", url, status)
                break  # erreur client : inutile de réessayer
            attente = 2 * attempt
            if status == 429:  # limitation de débit : respecter Retry-After, sinon attente croissante
                ra = exc.response.headers.get("Retry-After") if exc.response is not None else None
                attente = int(ra) if ra and ra.isdigit() else 10 * attempt
            log.warning("échec %s (tentative %d/%d) : %s — nouvel essai dans %ss", url, attempt, retries, exc, attente)
            time.sleep(attente)
        except requests.RequestException as exc:
            last_exc = exc
            log.warning("échec %s (tentative %d/%d) : %s", url, attempt, retries, exc)
            time.sleep(2 * attempt)
    if dest.exists():
        log.warning("utilisation d'une copie périmée du cache pour %s", url)
        return dest
    raise RuntimeError(f"Impossible de télécharger {url}") from last_exc


def source_date(url: str) -> Optional[str]:
    """Date (AAAA-MM-JJ) de dernière modification publiée par le serveur officiel, sinon date de téléchargement."""
    from email.utils import parsedate_to_datetime
    meta_path = Path(str(_cache_path(url)) + ".meta.json")
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("last_modified"):
            try:
                return parsedate_to_datetime(meta["last_modified"]).date().isoformat()
            except (TypeError, ValueError):
                pass
        if meta.get("fetched_at"):
            return meta["fetched_at"][:10]
    p = _cache_path(url)
    return datetime.fromtimestamp(p.stat().st_mtime).date().isoformat() if p.exists() else None


def load_json_file(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def fetch_json(url: str, **kw):
    with open(fetch(url, **kw), encoding="utf-8") as fh:
        return json.load(fh)


def fetch_zip_dir(url: str, **kw) -> Path:
    """Télécharge une archive ZIP et l'extrait (une seule fois par version téléchargée)."""
    zpath = fetch(url, **kw)
    out = zpath.with_suffix(".d")
    stamp = out / ".extracted"
    if stamp.exists() and stamp.stat().st_mtime >= zpath.stat().st_mtime:
        return out
    log.info("extraction %s", zpath.name)
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zpath) as zf:
        for member in zf.namelist():  # protection zip-slip
            target = (out / member).resolve()
            if not str(target).startswith(str(out.resolve())):
                raise RuntimeError(f"Chemin suspect dans l'archive : {member}")
        zf.extractall(out)
    stamp.touch()
    return out


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------
def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm_name(s: Optional[str]) -> str:
    """Nom normalisé pour rapprochement : majuscules, sans accents, séparateurs → espace."""
    if not s:
        return ""
    s = strip_accents(s).upper()
    s = re.sub(r"[^A-Z]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def first_given_name(s: Optional[str]) -> str:
    n = norm_name(s)
    return n.split(" ")[0] if n else ""


def parse_date(s) -> Optional[date]:
    if not s or not isinstance(s, str):
        return None
    s = s.strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def iso(d: Optional[date]) -> Optional[str]:
    return d.isoformat() if d else None


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def as_list(x):
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def text_of(x) -> Optional[str]:
    """Extrait la valeur texte d'un nœud JSON issu d'une conversion XML (gère xsi:nil et #text)."""
    if x is None:
        return None
    if isinstance(x, dict):
        if x.get("@xsi:nil") == "true":
            return None
        return x.get("#text")
    return str(x)


def date_debut_effective(mandat: dict) -> Optional[str]:
    """Début effectif d'un mandat AN : date de prise de fonction si postérieure à la date de début.

    Pour un député remplaçant (décès, démission, nomination au Gouvernement, élection partielle…), `dateDebut`
    reprend la date de l'élection générale alors que `mandature.datePriseFonction` donne l'entrée réelle en fonction.
    """
    deb = parse_date(mandat.get("dateDebut"))
    pf = parse_date(((mandat.get("mandature") or {}).get("datePriseFonction")))
    if pf and (deb is None or pf > deb):
        return pf.isoformat()
    return deb.isoformat() if deb else None


def load_config(name: str) -> dict:
    with open(CONFIG_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
