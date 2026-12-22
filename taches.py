"""File d'attente des conversions : plusieurs à la fois, annulation, reprise, historique."""
from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

import moteur

FICHIER_HISTORIQUE = moteur.DONNEES / "historique.json"
FICHIER_REGLAGES = moteur.DONNEES / "reglages.json"
DOSSIER_DEPOTS = moteur.DONNEES / "depots"
DOSSIER_MINIATURES = moteur.DONNEES / "miniatures"
MAX_HISTORIQUE = 300

MODELES_NOM = {
    "titre": "%(title).170B",
    "auteur-titre": "%(uploader).60B - %(title).150B",
    "titre-date": "%(title).160B %(upload_date>%Y-%m-%d)s",
}

REGLAGES_DEFAUT = {
    "dossier": str(moteur.dossier_par_defaut()),
    "format": "mp4",
    "qualites": {},            # dernière qualité choisie pour chaque format
    "nom": "titre",
    "simultanees": 2,
    "options": {"sans_son": False, "sous_titres": False, "volume": False, "taille_max": None, "pochette": True,
                "cote_max": None, "fusion": True},
    "formats": {},             # dernier format choisi pour chaque nature de fichier
    "ouvrir_a_la_fin": False,
    "raccourci_masque": False,
}
OPTIONS = ("sans_son", "sous_titres", "volume", "taille_max", "pochette", "cote_max")
COTES_MAX = (3840, 2560, 1920, 1280, 800)

EN_COURS = ("attente", "travail")


def _ecrire_json(chemin: Path, donnees) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_suffix(".tmp")
    tmp.write_text(json.dumps(donnees, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(chemin)


def _lire_json(chemin: Path, defaut):
    try:
        return json.loads(chemin.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return defaut


class Tache:
    CHAMPS = ("id", "source", "genre", "titre", "auteur", "site", "miniature", "duree", "format",
              "qualite", "debut", "fin", "dossier", "statut", "progression", "etape", "vitesse",
              "reste", "fichier", "taille", "erreur", "cree", "commence", "fini", "depot", "nom", "options",
              "nature", "sources")   # sources : les fichiers réunis dans un même PDF

    def __init__(self, **kw):
        for c in self.CHAMPS:
            setattr(self, c, kw.get(c))
        self.id = self.id or uuid.uuid4().hex[:10]
        self.statut = self.statut or "attente"
        self.progression = self.progression or 0.0
        self.cree = self.cree or time.time()
        self.options = self.options or {}
        self.arret = threading.Event()

    def vers_dict(self) -> dict:
        return {c: getattr(self, c) for c in self.CHAMPS}


def _options_utiles(options: dict, format: str) -> dict:
    """Ne garde que les options qui ont un sens pour ce format (pas de sous-titres dans un MP3)."""
    famille = moteur.FORMATS[format]["famille"]
    utiles = {"video": {"sans_son", "sous_titres", "taille_max", "volume"}, "audio": {"volume"}}.get(famille, set())
    if format in ("mp3", "m4a", "flac"):
        utiles = utiles | {"pochette"}
    if format in ("jpg", "webp", "avif"):
        utiles = {"taille_max", "cote_max"}
    if format in ("png", "tiff"):
        utiles = {"cote_max"}
    if famille == "video" and options.get("sans_son"):
        utiles = utiles - {"volume"}
    return {k: v for k, v in options.items() if k in utiles}


class Gestionnaire:
    def __init__(self):
        moteur.DONNEES.mkdir(parents=True, exist_ok=True)
        self.reglages = {**REGLAGES_DEFAUT, **_lire_json(FICHIER_REGLAGES, {})}
        self.reglages["options"] = {**REGLAGES_DEFAUT["options"], **(self.reglages.get("options") or {})}
        self.verrou = threading.RLock()
        self.condition = threading.Condition(self.verrou)
        self.taches: dict[str, Tache] = {}
        self.actives = 0
        self.revision = 0
        self.dernier_termine: Optional[Tache] = None
        for d in _lire_json(FICHIER_HISTORIQUE, []):
            t = Tache(**{k: d.get(k) for k in Tache.CHAMPS})
            if t.statut in EN_COURS:
                t.statut, t.erreur, t.etape = "echec", "Interrompue : l'outil a été fermé pendant la conversion.", None
            self.taches[t.id] = t
        self._nettoyer_depots()
        self._nettoyer_temp()
        for _ in range(4):
            threading.Thread(target=self._ouvrier, daemon=True).start()

    # ------------------------------------------------------------ état
    def etat(self) -> dict:
        with self.verrou:
            return {"revision": self.revision,
                    "taches": [t.vers_dict() for t in sorted(self.taches.values(), key=lambda t: t.cree, reverse=True)],
                    "reglages": self.reglages}

    def occupe(self) -> bool:
        with self.verrou:
            return any(t.statut in EN_COURS for t in self.taches.values())

    def _changer(self, sauver: bool = True):
        self.revision += 1
        if sauver:
            _ecrire_json(FICHIER_HISTORIQUE, [t.vers_dict() for t in
                         sorted(self.taches.values(), key=lambda t: t.cree)][-MAX_HISTORIQUE:])

    # ------------------------------------------------------------ réglages
    def regler(self, nouveaux: dict) -> dict:
        with self.condition:
            for cle in REGLAGES_DEFAUT:
                if cle in nouveaux:
                    self.reglages[cle] = nouveaux[cle]
            try:
                self.reglages["simultanees"] = max(1, min(4, int(self.reglages["simultanees"])))
            except (TypeError, ValueError):
                self.reglages["simultanees"] = 2
            self.reglages["options"] = {**REGLAGES_DEFAUT["options"], **(self.reglages.get("options") or {})}
            if self.reglages.get("nom") not in MODELES_NOM:
                self.reglages["nom"] = "titre"
            _ecrire_json(FICHIER_REGLAGES, self.reglages)
            self._changer(sauver=False)
            self.condition.notify_all()
            return self.reglages

    # ------------------------------------------------------------ actions
    def ajouter(self, elements: list[dict], format: str, qualite: Optional[str], debut=None, fin=None,
                options: Optional[dict] = None) -> list[str]:
        """Chaque élément peut porter son propre "format" et sa "qualite" ; sinon il prend ceux donnés ici."""
        choix = []
        for e in elements:
            f = e.get("format") or format
            if f not in moteur.FORMATS:
                raise moteur.ErreurConversion(f"Format inconnu : {f}")
            q = str((e.get("qualite") if e.get("format") else qualite) or moteur.FORMATS[f]["defaut"])
            if q not in [x for x, _ in moteur.FORMATS[f]["qualites"]]:
                raise moteur.ErreurConversion(f"Qualité « {q} » impossible en {moteur.FORMATS[f]['nom']}.")
            choix.append((f, q))
        debut_s, fin_s = moteur.lire_temps(debut), moteur.lire_temps(fin)
        if debut_s is not None and fin_s is not None and fin_s <= debut_s:
            raise moteur.ErreurConversion("La fin de l'extrait doit être après le début.")
        fusion = bool((options or {}).get("fusion"))
        options = {k: v for k, v in (options or {}).items() if k in OPTIONS}
        if options.get("cote_max") not in (None, "", 0) and options["cote_max"] not in COTES_MAX:
            raise moteur.ErreurConversion("Dimensions inconnues.")
        reunis = [e for e, (f, _) in zip(elements, choix) if f == "pdf" and str(e.get("source") or "").strip()]
        reunis = reunis if fusion and len(reunis) > 1 else []
        if options.get("taille_max") not in (None, "", 0) and options["taille_max"] not in moteur.TAILLES_MAX:
            raise moteur.ErreurConversion("Taille maximale inconnue.")
        ids = []
        with self.condition:
            maintenant = time.time()
            for i, e in enumerate(elements):
                source = str(e.get("source") or "").strip()
                if not source or any(e is r for r in reunis[1:]):
                    continue
                media = moteur.FORMATS[choix[i][0]]["famille"] not in ("image", "document")
                fusionne = bool(reunis) and e is reunis[0]
                t = Tache(source=source, genre="lien" if moteur.est_lien(source) else "fichier",
                          titre=(e.get("titre") or source) + (f" et {len(reunis) - 1} de plus" if fusionne else ""),
                          nature=e.get("nature"),
                          sources=[{"source": r["source"], "depot": r.get("depot")} for r in reunis] if fusionne else None, auteur=e.get("auteur"), site=e.get("site"),
                          miniature=e.get("miniature"), duree=e.get("duree"), depot=e.get("depot"),
                          nom=(e.get("nom") or "").strip() or None, options=_options_utiles(options, choix[i][0]),
                          format=choix[i][0], qualite=choix[i][1],
                          debut=debut_s if media else None, fin=fin_s if media else None, dossier=self.reglages["dossier"],
                          cree=maintenant + i * 0.001)
                self.taches[t.id] = t
                ids.append(t.id)
            self._changer()
            self.condition.notify_all()
        return ids

    def annuler(self, id: str):
        with self.condition:
            t = self.taches.get(id)
            if t and t.statut in EN_COURS:
                t.arret.set()
                if t.statut == "attente":
                    t.statut, t.etape, t.fini = "annulee", None, time.time()
                self._changer()

    def relancer(self, id: str):
        with self.condition:
            t = self.taches.get(id)
            if t and t.statut in ("echec", "annulee"):
                t.arret = threading.Event()
                t.statut, t.progression, t.erreur, t.etape, t.fini = "attente", 0.0, None, None, None
                t.dossier = self.reglages["dossier"]
                t.cree = time.time()
                self._changer()
                self.condition.notify_all()

    def retirer(self, id: str):
        with self.condition:
            t = self.taches.get(id)
            if not t:
                return
            if t.statut in EN_COURS:
                t.arret.set()
            del self.taches[id]
            self._supprimer_depot(t)
            self._changer()

    def annuler_tout(self):
        with self.condition:
            for t in self.taches.values():
                if t.statut in EN_COURS:
                    t.arret.set()
                    if t.statut == "attente":
                        t.statut, t.etape, t.fini = "annulee", None, time.time()
            self._changer()

    def relancer_echecs(self):
        for id, t in list(self.taches.items()):
            if t.statut == "echec":
                self.relancer(id)

    def vider(self):
        with self.condition:
            for id, t in list(self.taches.items()):
                if t.statut in ("termine", "annulee"):
                    del self.taches[id]
                    self._supprimer_depot(t)
            self._changer()

    def tache(self, id: str) -> Optional[Tache]:
        with self.verrou:
            return self.taches.get(id)

    # ------------------------------------------------------------ fichiers déposés
    @staticmethod
    def _depots(t: Tache) -> set:
        return {d for d in [t.depot, *(s.get("depot") for s in t.sources or [])] if d}

    def _supprimer_depot(self, t: Tache):
        utilises = set().union(*(self._depots(x) for x in self.taches.values()))
        for d in self._depots(t) - utilises:
            shutil.rmtree(DOSSIER_DEPOTS / d, ignore_errors=True)

    def _nettoyer_depots(self):
        utilises = set().union(*(self._depots(t) for t in self.taches.values()))
        if DOSSIER_DEPOTS.is_dir():
            for d in DOSSIER_DEPOTS.iterdir():
                if d.name not in utilises:
                    shutil.rmtree(d, ignore_errors=True)

    def _nettoyer_temp(self):
        """Retire les restes de plus d'un jour. Les récents peuvent servir à une commande lancée à côté."""
        for d in (moteur.DONNEES / "temp").glob("conv-*"):
            try:
                if time.time() - d.stat().st_mtime > 86400:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass

    # ------------------------------------------------------------ travail
    def _prochaine(self) -> Tache:
        with self.condition:
            while True:
                attente = sorted((t for t in self.taches.values() if t.statut == "attente"), key=lambda t: t.cree)
                if attente and self.actives < self.reglages["simultanees"]:
                    t = attente[0]
                    t.statut, t.commence, t.etape = "travail", time.time(), "Préparation"
                    self.actives += 1
                    self._changer()
                    return t
                self.condition.wait(timeout=2)

    def _ouvrier(self):
        while True:
            t = self._prochaine()
            dernier = [0.0]

            def rappel(pct, etape, details, t=t):
                with self.verrou:
                    t.progression = round(pct, 1)
                    t.etape = etape
                    t.vitesse = details.get("vitesse") or None
                    t.reste = details.get("reste") or None
                    self.revision += 1

            try:
                chemin = moteur.convertir([s["source"] for s in t.sources] if t.sources else t.source, format=t.format, qualite=t.qualite, dossier=t.dossier,
                                          debut=t.debut, fin=t.fin, nom=t.nom,
                                          **{k: v for k, v in (t.options or {}).items() if k in OPTIONS},
                                          modele_nom=MODELES_NOM.get(self.reglages.get("nom"), MODELES_NOM["titre"]),
                                          rappel=rappel, arret=t.arret)
                with self.condition:
                    t.statut, t.progression, t.fichier = "termine", 100.0, str(chemin)
                    t.taille = (sum(f.stat().st_size for f in chemin.iterdir()) if chemin.is_dir()
                                else chemin.stat().st_size if chemin.exists() else None)
                    self.dernier_termine = t
            except moteur.Annulee:
                with self.condition:
                    t.statut = "annulee"
            except moteur.ErreurConversion as e:
                with self.condition:
                    t.statut, t.erreur = "echec", str(e)
            except Exception as e:  # garde l'ouvrier en vie quoi qu'il arrive
                with self.condition:
                    t.statut, t.erreur = "echec", f"Erreur inattendue : {e}"
            finally:
                with self.condition:
                    t.fini, t.etape, t.vitesse, t.reste = time.time(), None, None, None
                    self.actives -= 1
                    if t.id in self.taches:
                        self._changer()
                    self.condition.notify_all()
                    fini_tout = not any(x.statut in EN_COURS for x in self.taches.values())
                if fini_tout and t.statut == "termine" and self.reglages.get("ouvrir_a_la_fin"):
                    try:
                        import os
                        os.startfile(t.dossier)
                    except OSError:
                        pass
