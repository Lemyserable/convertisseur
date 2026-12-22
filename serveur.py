"""Serveur local de l'interface (http://127.0.0.1:8765). Rien n'est accessible depuis le réseau."""
from __future__ import annotations

import json
import mimetypes
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import fichiers
import moteur
import taches

PORT = 8765
DOSSIER_UI = moteur.RACINE / "ui"
# certains PC ont ces types mal réglés dans le registre
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("text/javascript", ".js")
VERSION = "2.0"

DIALOGUE = r'''
import sys, json, tkinter as tk
from tkinter import filedialog
r = tk.Tk(); r.withdraw(); r.attributes("-topmost", True); r.lift(); r.focus_force(); r.update()
if sys.argv[1] == "dossier":
    p = filedialog.askdirectory(initialdir=sys.argv[2] or None, title="Choisir le dossier de destination", mustexist=False)
    print(json.dumps(p or ""))
else:
    p = filedialog.askopenfilenames(title="Choisir des fichiers à convertir", filetypes=[
        *((nom, " ".join("*" + e for e in exts)) for nom, exts in json.loads(sys.argv[3])),
        ("Tous les fichiers", "*.*")])
    print(json.dumps(list(p)))
'''


def _pythonw() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def chemins_raccourcis() -> dict:
    def dossier(nom: str) -> Path:
        res = subprocess.run(["powershell", "-NoProfile", "-Command", f"[Environment]::GetFolderPath('{nom}')"],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL,
                             creationflags=moteur.SANS_FENETRE)
        return Path(res.stdout.strip() or Path.home() / nom)
    return {"bureau": dossier("Desktop") / "Convertisseur.lnk",
            "demarrer": dossier("Programs") / "Convertisseur.lnk"}


def creer_raccourci(cible: Path) -> None:
    cible.parent.mkdir(parents=True, exist_ok=True)
    racine = str(moteur.RACINE)
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:CONV_LNK);"
        "$s.TargetPath = $env:CONV_PY; $s.Arguments = $env:CONV_PYW;"
        "$s.WorkingDirectory = $env:CONV_RACINE; $s.IconLocation = $env:CONV_ICO + ',0';"
        "$s.Description = 'Convertir des videos, des sons, des images et des documents'; $s.Save()")
    env = dict(os.environ, CONV_LNK=str(cible), CONV_PY=_pythonw(), CONV_PYW='"' + str(moteur.RACINE / "Convertisseur.pyw") + '"',
               CONV_RACINE=racine, CONV_ICO=str(DOSSIER_UI / "icone.ico"))
    res = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                         env=env, stdin=subprocess.DEVNULL, creationflags=moteur.SANS_FENETRE)
    if res.returncode != 0 or not cible.exists():
        raise moteur.ErreurConversion("Impossible de créer le raccourci : " + (res.stderr.strip() or "erreur inconnue"))


def dialogue(genre: str, initial: str = ""):
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        exe = exe[:-5] + ".exe" if Path(exe[:-5] + ".exe").exists() else exe
    n = moteur.NATURES
    types = [("Fichiers pris en charge", sorted(moteur.EXTENSIONS)), ("Vidéos et sons", sorted(n["video"] | n["audio"])),
             ("Images", sorted(n["image"])), ("Documents", sorted(n["pdf"] | n["texte"] | n["tableur"] | n["presentation"]))]
    res = subprocess.run([exe, "-c", DIALOGUE, genre, initial, json.dumps(types)], capture_output=True, text=True,
                         encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                         creationflags=moteur.SANS_FENETRE)
    try:
        return json.loads(res.stdout.strip() or "null")
    except ValueError:
        return None


class Application:
    def __init__(self):
        self.gestion = taches.Gestionnaire()
        self.outils = None
        self.raccourcis = {}
        self.maj = None  # état de la mise à jour de yt-dlp
        threading.Thread(target=self.charger_outils, daemon=True).start()
        self.dernier_contact = time.time()
        self.au_revoir = None
        self.serveur: ThreadingHTTPServer | None = None
        taches.DOSSIER_MINIATURES.mkdir(parents=True, exist_ok=True)

    def charger_outils(self):
        self.outils = moteur.outils()
        try:
            self.raccourcis = chemins_raccourcis()
        except OSError:
            self.raccourcis = {}

    def mettre_a_jour(self):
        self.maj = {"etat": "en cours"}
        try:
            res = subprocess.run(["winget", "upgrade", "--id", "yt-dlp.yt-dlp", "-e", "--silent",
                                  "--accept-source-agreements", "--accept-package-agreements",
                                  "--disable-interactivity"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 stdin=subprocess.DEVNULL, timeout=600, creationflags=moteur.SANS_FENETRE)
            texte = (res.stdout or "") + (res.stderr or "")
            moteur._cache_outils.clear()
            avant = (self.outils or {}).get("yt-dlp", {}).get("version")
            self.outils = moteur.outils()
            apres = self.outils.get("yt-dlp", {}).get("version")
            if apres and avant != apres:
                self.maj = {"etat": "fait", "message": f"yt-dlp mis à jour : {avant} → {apres}."}
            elif "No available upgrade" in texte or "Aucune mise à niveau" in texte or "aucune mise" in texte.lower() or res.returncode == 0:
                self.maj = {"etat": "fait", "message": f"yt-dlp est déjà à jour ({apres})."}
            else:
                self.maj = {"etat": "echec", "message": "La mise à jour a échoué. Lance « winget upgrade yt-dlp.yt-dlp » dans un terminal."}
        except (OSError, subprocess.SubprocessError):
            self.maj = {"etat": "echec", "message": "winget est introuvable. Mets yt-dlp à jour depuis sa page officielle."}

    # appelé régulièrement : ferme l'outil quand l'onglet est fermé et que plus rien ne tourne
    def surveiller(self):
        while True:
            time.sleep(2)
            if self.au_revoir and time.time() - self.au_revoir > 6 and self.au_revoir > self.dernier_contact - 0.5:
                if not self.gestion.occupe():
                    self.arreter()
                    return

    def arreter(self):
        if self.serveur:
            threading.Thread(target=self.serveur.shutdown, daemon=True).start()


APP: Application | None = None


class Gestionnaire(BaseHTTPRequestHandler):
    server_version = "Convertisseur"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    # ---------------------------------------------------------- réponses
    def _envoyer(self, code: int, corps: bytes, type_: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corps)

    def _json(self, donnees, code: int = 200):
        self._envoyer(code, json.dumps(donnees, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _erreur(self, message: str, code: int = 400):
        self._json({"erreur": message}, code)

    def _corps_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError:
            return {}

    def _origine_ok(self) -> bool:
        # refuse les requêtes envoyées par d'autres sites ouverts dans le navigateur
        origine = self.headers.get("Origin")
        hote = (self.headers.get("Host") or "").split(":")[0]
        if hote not in ("127.0.0.1", "localhost"):
            return False
        return origine is None or urlparse(origine).hostname in ("127.0.0.1", "localhost")

    # ---------------------------------------------------------- GET
    def do_GET(self):
        APP.dernier_contact = time.time()
        chemin = unquote(urlparse(self.path).path)
        if chemin == "/api/etat":
            etat = APP.gestion.etat()
            etat.update(outils=APP.outils, version=VERSION, maj=APP.maj, tailles_max=moteur.TAILLES_MAX,
                        raccourcis={k: v.exists() for k, v in APP.raccourcis.items()}, racine=str(moteur.RACINE),
                        python=sys.executable.replace("pythonw.exe", "python.exe"),
                        formats={k: {**v, "qualites": [list(q) for q in v["qualites"]]} for k, v in moteur.FORMATS.items()},
                        sorties=moteur.SORTIES,
                        extensions={e: n for n, exts in moteur.NATURES.items() for e in exts},
                        modeles=list(taches.MODELES_NOM))
            return self._json(etat)
        if chemin.startswith("/miniatures/"):
            f = taches.DOSSIER_MINIATURES / Path(chemin).name
            if f.is_file():
                return self._envoyer(200, f.read_bytes(), "image/jpeg")
            return self._envoyer(404, b"", "text/plain")
        if chemin in ("/", ""):
            chemin = "/index.html"
        fichier = (DOSSIER_UI / chemin.lstrip("/")).resolve()
        if DOSSIER_UI.resolve() not in fichier.parents or not fichier.is_file():
            return self._envoyer(404, "Introuvable".encode(), "text/plain; charset=utf-8")
        type_ = mimetypes.guess_type(fichier.name)[0] or "application/octet-stream"
        if type_.startswith("text/") or type_ in ("application/javascript",):
            type_ += "; charset=utf-8"
        self._envoyer(200, fichier.read_bytes(), type_)

    do_HEAD = do_GET

    # ---------------------------------------------------------- POST
    def do_POST(self):
        APP.dernier_contact = time.time()
        if not self._origine_ok():
            return self._erreur("Requête refusée.", 403)
        chemin = urlparse(self.path).path
        g = APP.gestion
        try:
            if chemin == "/api/televerser":
                return self._televerser()
            corps = self._corps_json()
            if chemin == "/api/analyser":
                return self._json(self._analyser(corps))
            if chemin == "/api/ajouter":
                ids = g.ajouter(corps.get("elements") or [], corps.get("format") or "mp4", corps.get("qualite"),
                                corps.get("debut"), corps.get("fin"), corps.get("options"))
                return self._json({"ids": ids})
            if chemin == "/api/reglages":
                return self._json(g.regler(corps))
            if chemin == "/api/annuler-tout":
                g.annuler_tout()
                return self._json({"ok": True})
            if chemin == "/api/relancer-echecs":
                g.relancer_echecs()
                return self._json({"ok": True})
            if chemin == "/api/raccourci":
                if not APP.raccourcis:
                    APP.raccourcis = chemins_raccourcis()
                cible = APP.raccourcis.get(corps.get("ou") or "bureau")
                if not cible:
                    return self._erreur("Emplacement inconnu.")
                creer_raccourci(cible)
                return self._json({"ok": True, "chemin": str(cible)})
            if chemin == "/api/mettre-a-jour":
                if not (APP.maj and APP.maj.get("etat") == "en cours"):
                    threading.Thread(target=APP.mettre_a_jour, daemon=True).start()
                return self._json({"ok": True})
            if chemin == "/api/vider":
                g.vider()
                return self._json({"ok": True})
            if chemin == "/api/choisir-dossier":
                d = dialogue("dossier", g.reglages.get("dossier", ""))
                if d:
                    g.regler({"dossier": str(Path(d))})
                return self._json({"dossier": g.reglages["dossier"], "change": bool(d)})
            if chemin == "/api/choisir-fichiers":
                choisis = dialogue("fichiers") or []
                elements = []
                erreurs = []
                for f in choisis:
                    try:
                        elements.append(self._info_fichier(Path(f)))
                    except moteur.ErreurConversion as e:     # un fichier illisible ne bloque pas les autres
                        erreurs.append({"source": f, "erreur": str(e)})
                return self._json({"elements": elements, "erreurs": erreurs})
            if chemin == "/api/ouvrir-dossier":
                d = Path(corps.get("dossier") or g.reglages["dossier"])
                d.mkdir(parents=True, exist_ok=True)
                os.startfile(str(d))
                return self._json({"ok": True})
            if chemin == "/api/au-revoir":
                APP.au_revoir = time.time()
                return self._json({"ok": True})
            if chemin == "/api/quitter":
                self._json({"ok": True})
                APP.arreter()
                return
            if chemin.startswith("/api/taches/"):
                _, _, _, id, action = (chemin.split("/") + [""])[:5]
                t = g.tache(id)
                if not t:
                    return self._erreur("Conversion introuvable.", 404)
                if action == "annuler":
                    g.annuler(id)
                elif action == "relancer":
                    g.relancer(id)
                elif action == "retirer":
                    g.retirer(id)
                elif action == "afficher":
                    if t.fichier and Path(t.fichier).exists():
                        subprocess.Popen(f'explorer /select,"{t.fichier}"')
                    else:
                        return self._erreur("Le fichier n'est plus là : il a été déplacé ou supprimé.", 404)
                elif action == "lire":
                    if t.fichier and Path(t.fichier).exists():
                        os.startfile(t.fichier)
                    else:
                        return self._erreur("Le fichier n'est plus là : il a été déplacé ou supprimé.", 404)
                else:
                    return self._erreur("Action inconnue.", 404)
                return self._json({"ok": True})
            return self._erreur("Adresse inconnue.", 404)
        except moteur.ErreurConversion as e:
            return self._erreur(str(e))
        except Exception as e:  # l'interface affiche le message au lieu de rester bloquée
            return self._erreur(f"Erreur inattendue : {e}", 500)

    def _analyser(self, corps: dict) -> dict:
        lien = (corps.get("source") or "").strip()
        if not lien:
            raise moteur.ErreurConversion("Lien vide.")
        if not moteur.est_lien(lien):
            p = Path(lien.strip('"'))
            if p.is_file():
                return self._info_fichier(p)
            raise moteur.ErreurConversion("Ce n'est ni un lien (https://…) ni un fichier existant.")
        return moteur.analyser_lien(lien)

    def _info_fichier(self, p: Path, depot: str | None = None) -> dict:
        info = moteur.analyser_fichier(p)
        info["depot"] = depot
        if info["video"] or info["nature"] in ("image", "pdf"):
            nom = uuid.uuid5(uuid.NAMESPACE_URL, f"{p}|{p.stat().st_mtime}").hex[:16] + ".jpg"
            cible = taches.DOSSIER_MINIATURES / nom
            if cible.exists() or self._miniature(p, cible, info):
                info["miniature"] = f"/miniatures/{nom}"
        return info

    @staticmethod
    def _miniature(p: Path, cible: Path, info: dict) -> bool:
        if info["video"]:
            return moteur.creer_miniature(p, cible, info["duree"])
        (moteur.DONNEES / "temp").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="conv-", dir=moteur.DONNEES / "temp", ignore_cleanup_errors=True) as d:
            return fichiers.miniature(p, info["nature"], cible, Path(d))

    def _televerser(self):
        nom = moteur.nom_sur(unquote(self.headers.get("X-Nom") or "fichier"))
        n = int(self.headers.get("Content-Length") or 0)
        if Path(nom).suffix.lower() not in moteur.EXTENSIONS:
            # on vide quand même le corps pour garder la connexion saine
            while n > 0:
                n -= len(self.rfile.read(min(n, 1 << 20)) or b"x")
            return self._erreur(f"« {nom} » n'est pas un type de fichier pris en charge.")
        depot = uuid.uuid4().hex[:12]
        dossier = taches.DOSSIER_DEPOTS / depot
        dossier.mkdir(parents=True, exist_ok=True)
        cible = dossier / nom
        with open(cible, "wb") as f:
            while n > 0:
                bloc = self.rfile.read(min(n, 1 << 20))
                if not bloc:
                    break
                f.write(bloc)
                n -= len(bloc)
        try:
            return self._json(self._info_fichier(cible, depot))
        except moteur.ErreurConversion:
            import shutil
            shutil.rmtree(dossier, ignore_errors=True)
            raise


def port_libre(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def deja_lance(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/etat", timeout=2) as r:
            return r.headers.get("Server", "").startswith("Convertisseur") and r.status == 200
    except OSError:
        return False


class Serveur(ThreadingHTTPServer):
    # Windows laisse sinon deux programmes écouter le même port
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def demarrer(port: int = PORT, ouvrir: bool = True):
    global APP
    try:
        serveur = Serveur(("127.0.0.1", port), Gestionnaire)
    except OSError:
        # le port est pris : soit le convertisseur tourne déjà, soit un autre programme l'occupe
        if deja_lance(port):
            if ouvrir:
                webbrowser.open(f"http://127.0.0.1:{port}/")
            return
        serveur = Serveur(("127.0.0.1", 0), Gestionnaire)
        port = serveur.server_address[1]
    APP = Application()
    APP.serveur = serveur
    threading.Thread(target=APP.surveiller, daemon=True).start()
    if ouvrir:
        threading.Timer(0.4, lambda: webbrowser.open(f"http://127.0.0.1:{port}/")).start()
    print(f"Convertisseur prêt : http://127.0.0.1:{port}/  (Ctrl+C pour arrêter)")
    try:
        serveur.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        serveur.server_close()


if __name__ == "__main__":
    demarrer(ouvrir="--sans-navigateur" not in sys.argv,
             port=int(next((a.split("=")[1] for a in sys.argv if a.startswith("--port=")), PORT)))
