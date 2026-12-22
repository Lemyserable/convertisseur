"""Moteur du convertisseur : liens vidéo (YouTube et ~1 800 sites), vidéos, sons, images et documents.

S'appuie sur yt-dlp (téléchargement) et ffmpeg (vidéo et son) ; les images et les documents sont
dans fichiers.py. Utilisable depuis n'importe quel projet Python :

    import sys; sys.path.insert(0, r"<dossier du convertisseur>")
    from moteur import convertir
    chemin = convertir("https://www.youtube.com/watch?v=...", format="mp3", qualite="320")

À utiliser pour tes propres vidéos ou du contenu que tu as le droit de télécharger.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

RACINE = Path(__file__).resolve().parent
DONNEES = RACINE / "donnees"
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# --------------------------------------------------------------------------- formats

QUALITES_VIDEO = [("max", "Meilleure"), ("2160", "2160p (4K)"), ("1440", "1440p"),
                  ("1080", "1080p"), ("720", "720p"), ("480", "480p"), ("360", "360p")]
QUALITES_AUDIO = [("320", "320 kb/s"), ("256", "256 kb/s"), ("192", "192 kb/s"), ("128", "128 kb/s")]
QUALITES_OPUS = [("160", "160 kb/s"), ("128", "128 kb/s"), ("96", "96 kb/s")]
QUALITES_SANS_PERTE = [("max", "Sans perte")]
QUALITES_IMAGE = [("95", "Maximale"), ("88", "Très bonne"), ("70", "Légère")]
QUALITES_GIF = [("720", "720 px de large"), ("480", "480 px de large"), ("320", "320 px de large")]

FORMATS = {
    "mp4":  {"nom": "MP4",  "famille": "video", "qualites": QUALITES_VIDEO, "defaut": "1080",
             "aide": "Vidéo lisible partout"},
    "mkv":  {"nom": "MKV",  "famille": "video", "qualites": QUALITES_VIDEO, "defaut": "max",
             "aide": "Garde les pistes d'origine"},
    "webm": {"nom": "WEBM", "famille": "video", "qualites": QUALITES_VIDEO, "defaut": "1080",
             "aide": "Pour le web"},
    "mov":  {"nom": "MOV",  "famille": "video", "qualites": QUALITES_VIDEO, "defaut": "1080",
             "aide": "Pour le montage (Final Cut, Premiere)"},
    "mp3":  {"nom": "MP3",  "famille": "audio", "qualites": QUALITES_AUDIO, "defaut": "320",
             "aide": "Musique lisible partout"},
    "m4a":  {"nom": "M4A",  "famille": "audio", "qualites": QUALITES_AUDIO, "defaut": "256",
             "aide": "AAC, idéal sur iPhone"},
    "wav":  {"nom": "WAV",  "famille": "audio", "qualites": QUALITES_SANS_PERTE, "defaut": "max",
             "aide": "Non compressé, pour le montage"},
    "flac": {"nom": "FLAC", "famille": "audio", "qualites": QUALITES_SANS_PERTE, "defaut": "max",
             "aide": "Sans perte, plus léger que WAV"},
    "opus": {"nom": "OPUS", "famille": "audio", "qualites": QUALITES_OPUS, "defaut": "128",
             "aide": "Très léger à qualité égale"},
    "gif":  {"nom": "GIF",  "famille": "animation", "qualites": QUALITES_GIF, "defaut": "480",
             "aide": "Animation sans son"},
    "jpg":  {"nom": "JPG",  "famille": "image", "qualites": QUALITES_IMAGE, "defaut": "88",
             "aide": "Photo lisible partout, sans transparence"},
    "png":  {"nom": "PNG",  "famille": "image", "qualites": QUALITES_SANS_PERTE, "defaut": "max",
             "aide": "Sans perte, garde la transparence"},
    "webp": {"nom": "WEBP", "famille": "image", "qualites": QUALITES_IMAGE, "defaut": "88",
             "aide": "Plus léger que JPG, pour le web"},
    "avif": {"nom": "AVIF", "famille": "image", "qualites": QUALITES_IMAGE, "defaut": "70",
             "aide": "Le plus léger, pour les navigateurs récents"},
    "tiff": {"nom": "TIFF", "famille": "image", "qualites": QUALITES_SANS_PERTE, "defaut": "max",
             "aide": "Pour l'impression"},
    "ico":  {"nom": "ICO",  "famille": "image", "qualites": [("max", "De 16 à 256 px")], "defaut": "max",
             "aide": "Icône pour Windows ou un site"},
    "pdf":  {"nom": "PDF",  "famille": "document", "qualites": [("max", "Mise en page conservée")], "defaut": "max",
             "aide": "Lisible et imprimable partout"},
    "docx": {"nom": "Word", "famille": "document", "qualites": [("max", "Texte modifiable")], "defaut": "max",
             "aide": "Document Word (DOCX). Depuis un PDF, la mise en page peut bouger"},
    "odt":  {"nom": "ODT",  "famille": "document", "qualites": [("max", "Texte modifiable")], "defaut": "max",
             "aide": "Document LibreOffice"},
    "txt":  {"nom": "TXT",  "famille": "document", "qualites": [("max", "Texte seul")], "defaut": "max",
             "aide": "Le texte seul, sans mise en page"},
    "html": {"nom": "HTML", "famille": "document", "qualites": [("max", "Images incluses")], "defaut": "max",
             "aide": "Page web"},
    "xlsx": {"nom": "Excel", "famille": "document", "qualites": [("max", "Tableau modifiable")], "defaut": "max",
             "aide": "Classeur Excel (XLSX)"},
    "csv":  {"nom": "CSV",  "famille": "document", "qualites": [("point-virgule", "Pour Excel en français (;)"),
             ("virgule", "Standard (,)")], "defaut": "point-virgule",
             "aide": "Tableau en texte brut, un fichier par feuille"},
}

EXTENSIONS_MEDIA = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".wmv", ".flv", ".m4v", ".mpg",
                    ".mpeg", ".ts", ".3gp", ".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus",
                    ".aac", ".wma", ".aiff", ".gif"}
SONS = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".wma", ".aiff"}

# nature d'un fichier d'après son extension, et ce qu'on peut en faire
NATURES = {
    "image": {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".avif", ".heic", ".heif", ".bmp", ".tif", ".tiff", ".ico", ".svg"},
    "pdf": {".pdf"},
    "texte": {".docx", ".doc", ".odt", ".rtf", ".txt", ".md", ".markdown", ".html", ".htm"},
    "tableur": {".xlsx", ".xls", ".xlsm", ".ods", ".csv", ".tsv"},
    "presentation": {".pptx", ".ppt", ".ppsx", ".pps", ".odp"},
    "audio": SONS,
    "video": EXTENSIONS_MEDIA - SONS,
}
EXTENSIONS = set().union(*NATURES.values())
SORTIES = {
    "video": ["mp4", "mkv", "webm", "mov", "mp3", "m4a", "wav", "flac", "opus", "gif"],
    "audio": ["mp3", "m4a", "wav", "flac", "opus"],
    "image": ["jpg", "png", "webp", "avif", "tiff", "ico", "pdf"],
    "pdf": ["docx", "txt", "jpg", "png", "webp", "tiff", "pdf"],
    "texte": ["pdf", "docx", "odt", "txt", "html"],
    "tableur": ["pdf", "xlsx", "csv"],
    "presentation": ["pdf", "jpg", "png", "webp"],
}
NOMS_NATURE = {"video": "une vidéo", "audio": "un son", "image": "une image", "pdf": "un PDF", "texte": "un document texte",
               "tableur": "un tableau", "presentation": "une présentation"}


def nature(source: str | Path) -> str:
    """image, pdf, texte, tableur, presentation, audio ou video (tout le reste, liens compris)."""
    ext = Path(str(source)).suffix.lower()
    return next((n for n, exts in NATURES.items() if ext in exts), "video")


class ErreurConversion(Exception):
    """Erreur lisible, déjà formulée pour l'utilisateur."""


class Annulee(Exception):
    pass


# --------------------------------------------------------------------------- outils

_cache_outils: dict[str, Optional[str]] = {}


def trouver_outil(nom: str) -> Optional[str]:
    if nom in _cache_outils:
        return _cache_outils[nom]
    chemin = shutil.which(nom)
    if not chemin:
        # winget installe parfois sans que le PATH de la session soit à jour
        base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        if base.is_dir():
            trouves = sorted(base.glob(f"*/**/{nom}.exe"))
            chemin = str(trouves[0]) if trouves else None
    _cache_outils[nom] = chemin
    return chemin


def outils() -> dict:
    """Chemins et versions des programmes utilisés."""
    res = {}
    for nom, arg in (("yt-dlp", "--version"), ("ffmpeg", "-version"), ("ffprobe", "-version")):
        chemin = trouver_outil(nom)
        version = None
        if chemin:
            try:
                sortie = subprocess.run([chemin, arg], capture_output=True, text=True, timeout=15,
                                        stdin=subprocess.DEVNULL, creationflags=SANS_FENETRE).stdout.strip().splitlines()[0]
                m = re.search(r"version\s+(\S+)", sortie)
                version = m.group(1) if m else sortie
                version = re.sub(r"-(full|essentials)_build.*$", "", version)
            except (OSError, subprocess.SubprocessError, IndexError):
                pass
        res[nom] = {"chemin": chemin, "version": version}
    import fichiers
    lo = fichiers.trouver_libreoffice()
    res["LibreOffice"] = {"chemin": lo, "version": "installé" if lo else None}
    modules = {"Pillow": fichiers.Image and __import__("PIL"), "pypdf": fichiers.pypdf}
    for nom, m in modules.items():
        res[nom] = {"chemin": str(Path(m.__file__).parent) if m else None, "version": getattr(m, "__version__", None) if m else None}
    return res


def _exiger(nom: str) -> str:
    chemin = trouver_outil(nom)
    if not chemin:
        paquet = "yt-dlp.yt-dlp" if nom == "yt-dlp" else "Gyan.FFmpeg"
        raise ErreurConversion(f"{nom} est introuvable. Installe-le avec : winget install {paquet}")
    return chemin


# --------------------------------------------------------------------------- utilitaires

def est_lien(source: str) -> bool:
    return bool(re.match(r"^https?://", str(source).strip(), re.I))


def lire_temps(valeur) -> Optional[float]:
    """'90', '1:30', '01:02:03' ou '1,5' -> secondes. Vide -> None."""
    if valeur is None or valeur == "":
        return None
    if isinstance(valeur, (int, float)):
        return float(valeur)
    texte = str(valeur).strip().replace(",", ".")
    if not texte:
        return None
    morceaux = texte.split(":")
    if len(morceaux) > 3:
        raise ErreurConversion(f"Temps illisible : « {valeur} ». Écris-le comme 1:30 ou 90.")
    total = 0.0
    try:
        for m in morceaux:
            total = total * 60 + float(m)
    except ValueError:
        raise ErreurConversion(f"Temps illisible : « {valeur} ». Écris-le comme 1:30 ou 90.") from None
    return total


def ecrire_temps(secondes: Optional[float], sep: str = ":") -> str:
    if secondes is None:
        return ""
    s = int(round(secondes))
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h}{sep}{m:02d}{sep}{s:02d}" if h else f"{m}{sep}{s:02d}"


def nom_sur(nom: str) -> str:
    nom = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", nom)
    nom = re.sub(r"\s+", " ", nom).strip(" .")
    return (nom[:180] or "conversion").rstrip(" .")


def chemin_libre(chemin: Path) -> Path:
    if not chemin.exists():
        return chemin
    for i in range(2, 1000):
        candidat = chemin.with_name(f"{chemin.stem} ({i}){chemin.suffix}")
        if not candidat.exists():
            return candidat
    return chemin.with_name(f"{chemin.stem} {uuid.uuid4().hex[:6]}{chemin.suffix}")


def dossier_par_defaut() -> Path:
    return Path.home() / "Downloads" / "Convertisseur"


def message_erreur(texte: str) -> str:
    t = texte.lower()
    regles = [
        ("private video", "Cette vidéo est privée."),
        ("confirm your age", "YouTube demande une connexion : la vidéo est soumise à une limite d'âge."),
        ("not a bot", "YouTube bloque temporairement le téléchargement. Mets yt-dlp à jour ou réessaie plus tard."),
        ("members-only", "Vidéo réservée aux membres de la chaîne."),
        ("video unavailable", "Vidéo indisponible : supprimée, privée ou bloquée dans ton pays."),
        ("is not available", "Vidéo indisponible : supprimée, privée ou bloquée dans ton pays."),
        ("unsupported url", "Ce lien n'est pas pris en charge."),
        ("http error 404", "Page introuvable (404). Vérifie le lien."),
        ("http error 403", "Accès refusé par le site (403). Mettre yt-dlp à jour règle souvent le problème."),
        ("http error 429", "Le site limite les téléchargements (429). Réessaie dans quelques minutes."),
        ("requested format is not available", "Ce format n'est pas disponible pour cette vidéo."),
        ("getaddrinfo", "Pas de connexion à Internet, ou le site ne répond pas."),
        ("timed out", "Le site met trop de temps à répondre. Réessaie."),
        ("no such file", "Le fichier source est introuvable."),
        ("invalid data found", "Ce fichier n'est pas une vidéo ou un son lisible."),
        ("does not contain any stream", "Ce fichier ne contient ni image ni son."),
        ("no space left", "Le disque est plein."),
        ("permission denied", "Accès refusé au dossier de destination."),
    ]
    for cle, message in regles:
        if cle in t:
            return message
    lignes = [l for l in texte.strip().splitlines() if l.strip()]
    erreurs = [l for l in lignes if l.startswith("ERROR")]
    ligne = (erreurs or lignes or ["Erreur inconnue."])[-1]
    ligne = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?([\w-]{6,}:\s*)?", "", ligne)
    return ligne[:300]


def _lancer(cmd: list[str], timeout: int = 90) -> str:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=timeout, stdin=subprocess.DEVNULL, creationflags=SANS_FENETRE)
    except subprocess.TimeoutExpired:
        raise ErreurConversion("Le site met trop de temps à répondre. Réessaie.") from None
    if res.returncode != 0:
        raise ErreurConversion(message_erreur(res.stderr or res.stdout))
    return res.stdout


# --------------------------------------------------------------------------- analyse

def analyser_lien(url: str) -> dict:
    """Titre, durée, miniature d'un lien. Une playlist renvoie la liste de ses vidéos."""
    url = url.strip()
    cmd = [_exiger("yt-dlp"), "-J", "--flat-playlist", "--no-warnings", "--socket-timeout", "20"]
    # un lien « watch?v=…&list=… » désigne la vidéo, pas toute la playlist
    if re.search(r"[?&]v=", url):
        cmd.append("--no-playlist")
    donnees = json.loads(_lancer(cmd + [url]))
    if donnees.get("_type") == "playlist":
        elements = []
        for e in donnees.get("entries") or []:
            if not e:
                continue
            lien = e.get("webpage_url") or e.get("url")
            if lien and not est_lien(lien) and e.get("ie_key") == "Youtube":
                lien = f"https://www.youtube.com/watch?v={lien}"
            miniatures = e.get("thumbnails") or []
            elements.append({
                "type": "lien", "source": lien, "titre": e.get("title") or lien,
                "duree": e.get("duration"), "auteur": e.get("uploader") or e.get("channel"),
                "miniature": miniatures[-1].get("url") if miniatures else None,
                "site": donnees.get("extractor_key"),
            })
        return {"type": "playlist", "titre": donnees.get("title") or "Playlist",
                "auteur": donnees.get("uploader") or donnees.get("channel"), "elements": elements}
    formats = donnees.get("formats") or []
    hauteurs = sorted({f.get("height") for f in formats
                       if f.get("height") and f.get("vcodec") not in (None, "none")})
    sous_titres = sorted(set(donnees.get("subtitles") or {}))
    return {
        "type": "lien", "source": donnees.get("webpage_url") or url,
        "titre": donnees.get("title") or url, "duree": donnees.get("duration"),
        "auteur": donnees.get("uploader") or donnees.get("channel"),
        "miniature": donnees.get("thumbnail"), "site": donnees.get("extractor_key"),
        "direct": bool(donnees.get("is_live")),
        "video": bool(hauteurs) or not formats or any(f.get("vcodec") not in (None, "none") for f in formats),
        "hauteur": hauteurs[-1] if hauteurs else donnees.get("height"),
        "sous_titres": sous_titres,
        "sous_titres_auto": bool(donnees.get("automatic_captions")),
    }


def analyser_fichier(chemin: str | Path) -> dict:
    chemin = Path(chemin)
    if not chemin.is_file():
        raise ErreurConversion(f"Fichier introuvable : {chemin}")
    genre = nature(chemin)
    if genre not in ("video", "audio"):
        import fichiers
        return {"type": "fichier", "nature": genre, "source": str(chemin), "titre": chemin.stem, "duree": None,
                "video": None, "audio": None, "taille": chemin.stat().st_size,
                "site": chemin.suffix.lstrip(".").upper(), **fichiers.analyser(chemin, genre)}
    sortie = _lancer([_exiger("ffprobe"), "-v", "error", "-print_format", "json",
                      "-show_format", "-show_streams", str(chemin)])
    d = json.loads(sortie)
    flux = d.get("streams") or []
    video = next((s for s in flux if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = any(s.get("codec_type") == "audio" for s in flux)
    if not video and not audio:
        raise ErreurConversion("Ce fichier ne contient ni image ni son.")
    try:
        duree = float((d.get("format") or {}).get("duration") or 0) or None
    except ValueError:
        duree = None
    return {
        "type": "fichier", "nature": "video" if video else "audio",
        "source": str(chemin), "titre": chemin.stem, "duree": duree,
        "video": bool(video), "audio": audio,
        "largeur": video.get("width") if video else None, "hauteur": video.get("height") if video else None,
        "vcodec": video.get("codec_name") if video else None,
        "acodec": next((s.get("codec_name") for s in flux if s.get("codec_type") == "audio"), None),
        "taille": chemin.stat().st_size, "site": chemin.suffix.lstrip(".").upper(),
    }


def creer_miniature(chemin: str | Path, sortie: str | Path, duree: Optional[float] = None) -> bool:
    instant = min(max((duree or 0) * 0.1, 0), 5)
    try:
        subprocess.run([_exiger("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{instant:.2f}",
                        "-i", str(chemin), "-frames:v", "1", "-vf", "scale=320:-2", str(sortie)],
                       capture_output=True, timeout=30, stdin=subprocess.DEVNULL, creationflags=SANS_FENETRE)
    except (OSError, subprocess.SubprocessError, ErreurConversion):
        return False
    return Path(sortie).is_file()


# --------------------------------------------------------------------------- exécution

Rappel = Callable[[float, str, dict], None]


def _plage(rappel: Optional[Rappel], debut: float, fin: float) -> Rappel:
    def r(pct: float, etape: str, details: dict):
        if rappel:
            rappel(debut + (fin - debut) * max(0.0, min(pct, 100.0)) / 100.0, etape, details)
    return r


def _suivre(proc: subprocess.Popen, arret: Optional[threading.Event], ligne_cb: Callable[[str], None]) -> tuple[int, str]:
    """Lit stdout ligne à ligne, garde stderr, arrête le processus si `arret` est levé."""
    erreurs: list[str] = []

    def lire_err():
        for l in proc.stderr:
            erreurs.append(l)
            del erreurs[:-60]

    t = threading.Thread(target=lire_err, daemon=True)
    t.start()

    def surveiller():
        while proc.poll() is None:
            if arret is not None and arret.is_set():
                proc.terminate()
                return
            time.sleep(0.2)

    threading.Thread(target=surveiller, daemon=True).start()
    for ligne in proc.stdout:
        ligne_cb(ligne.rstrip("\r\n"))
    code = proc.wait()
    t.join(timeout=2)
    if arret is not None and arret.is_set():
        raise Annulee()
    return code, "".join(erreurs)


def _popen(cmd: list[str]) -> subprocess.Popen:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", creationflags=SANS_FENETRE, env=env)


def _suffixe_extrait(debut: Optional[float], fin: Optional[float]) -> str:
    if debut is None and fin is None:
        return ""
    return f" (extrait {ecrire_temps(debut or 0, 'm') if debut else '0m00'}-{ecrire_temps(fin, 'm') if fin else 'fin'})"


LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"
LANGUES_SOUS_TITRES = "fr,fr-FR,fr-CA,en,en-US,en-GB"


def _telecharger(url: str, format: str, qualite: str, dossier: Path, debut, fin, modele_nom: str,
                 rappel: Optional[Rappel], arret: Optional[threading.Event],
                 sous_titres: bool = False, pochette: bool = True, volume: bool = False) -> Path:
    fam = FORMATS[format]["famille"]
    ffmpeg = _exiger("ffmpeg")
    modele = nom_sur(modele_nom) if not modele_nom.startswith("%(") else modele_nom
    cmd = [_exiger("yt-dlp"), "--no-playlist", "--newline", "--progress", "--no-warnings",
           "--windows-filenames", "--no-mtime", "--no-part", "--socket-timeout", "30",
           "--ffmpeg-location", str(Path(ffmpeg).parent),
           "-P", str(dossier), "-o", f"{modele}.%(ext)s",
           "--print", "after_move:filepath",
           "--progress-template",
           "download:§%(progress._percent_str)s§%(progress._speed_str)s§%(progress._eta_str)s§%(info.vcodec)s§%(info.format_id)s",
           "--embed-metadata"]
    if fam == "audio":
        qualite_audio = "0" if qualite == "max" else f"{qualite}K"
        cmd += ["-f", "ba/b", "-x", "--audio-format", format, "--audio-quality", qualite_audio]
        if pochette and format in ("mp3", "m4a", "flac"):
            cmd += ["--embed-thumbnail"]
        if volume and format in ("mp3", "flac", "wav"):  # ces formats sont toujours réencodés
            cmd += ["--ppa", f"ExtractAudio+ffmpeg_o:-af {LOUDNORM}"]
    else:
        tri = "res" if qualite == "max" else f"res:{qualite}"
        if format == "webm":
            cmd += ["-f", "bv*[ext=webm]+ba[ext=webm]/bv*+ba/b", "-S", f"{tri},vcodec:vp9,acodec:opus",
                    "--merge-output-format", "webm/mkv"]
        elif format == "mkv":
            cmd += ["-f", "bv*+ba/b", "-S", tri, "--merge-output-format", "mkv"]
        else:  # mp4, et mov / gif qui partent d'un mp4
            cmd += ["-f", "bv*+ba/b", "-S", f"{tri},vcodec:h264,acodec:aac",
                    "--merge-output-format", "mp4", "--remux-video", "mp4"]
    if sous_titres and fam == "video":
        cmd += ["--write-subs", "--write-auto-subs", "--sub-langs", LANGUES_SOUS_TITRES, "--embed-subs"]
    if debut is not None or fin is not None:
        cmd += ["--download-sections", f"*{debut or 0}-{fin if fin is not None else 'inf'}",
                "--force-keyframes-at-cuts"]
    cmd.append(url)

    poids = [(0, 90)] if fam == "audio" else [(0, 80), (80, 93)]
    etat = {"partie": 0, "format": None, "chemin": None, "dernier": 0.0}

    def ligne_cb(ligne: str):
        if ligne.startswith("§"):
            morceaux = ligne.split("§")[1:]
            try:
                pct = float(morceaux[0].strip().rstrip("%"))
            except (ValueError, IndexError):
                return
            fid = morceaux[4] if len(morceaux) > 4 else None
            if etat["format"] is not None and fid != etat["format"]:
                etat["partie"] = min(etat["partie"] + 1, len(poids) - 1)
            etat["format"] = fid
            a, b = poids[etat["partie"]]
            audio_seul = len(morceaux) > 3 and morceaux[3] == "none" and fam != "audio"
            etape = "Téléchargement du son" if audio_seul else "Téléchargement"
            details = {"vitesse": morceaux[1].strip() if len(morceaux) > 1 else "",
                       "reste": morceaux[2].strip() if len(morceaux) > 2 else ""}
            valeur = a + (b - a) * pct / 100
            if valeur >= etat["dernier"]:
                etat["dernier"] = valeur
                if rappel:
                    rappel(valeur, etape, details)
            if pct >= 100 and etat["partie"] == len(poids) - 1 and rappel:
                rappel(poids[-1][1], "Finalisation", {})
        elif ligne and not ligne.startswith("[") and (os.path.isabs(ligne)):
            etat["chemin"] = ligne

    if rappel:
        rappel(0, "Préparation", {})
    debut_t = time.time()
    code, erreurs = _suivre(_popen(cmd), arret, ligne_cb)
    if code != 0:
        raise ErreurConversion(message_erreur(erreurs))
    chemin = Path(etat["chemin"]) if etat["chemin"] else None
    if not chemin or not chemin.is_file():
        recents = [p for p in dossier.iterdir() if p.is_file() and p.stat().st_mtime >= debut_t - 2]
        if not recents:
            raise ErreurConversion("Le téléchargement s'est terminé sans produire de fichier.")
        chemin = max(recents, key=lambda p: p.stat().st_size)
    return chemin


COPIE_POSSIBLE = {"mp4": {"h264", "hevc", "av1", "vp9"}, "mov": {"h264", "hevc"}, "mkv": None}
TAILLES_MAX = [1, 2, 5, 10, 25, 50, 100, 500]


def _debit_video(taille_mo: float, longueur: float, audio_k: int, marge: float = 0.92) -> float:
    """Débit vidéo (kb/s) pour que le fichier tienne dans `taille_mo` Mo."""
    return taille_mo * 1024 * 1024 * 8 * marge / max(longueur, 0.1) / 1000 - audio_k


def _convertir_fichier(src: Path, format: str, qualite: str, sortie: Path, debut, fin,
                       rappel: Optional[Rappel], arret: Optional[threading.Event], copie: bool = False,
                       sans_son: bool = False, volume: bool = False, taille_max: Optional[float] = None,
                       sous_titres: bool = False) -> Path:
    info = analyser_fichier(src)
    fam = FORMATS[format]["famille"]
    if fam in ("video", "animation") and not info["video"]:
        raise ErreurConversion("Ce fichier ne contient que du son : choisis un format audio.")
    if fam == "audio" and not info["audio"]:
        raise ErreurConversion("Ce fichier ne contient pas de son.")
    duree_src = info["duree"] or 0
    d0 = debut or 0
    d1 = fin if fin is not None else duree_src
    if duree_src and d0 >= duree_src:
        raise ErreurConversion(f"Le début ({ecrire_temps(d0)}) dépasse la durée du fichier ({ecrire_temps(duree_src)}).")
    if d1 is not None and d1 <= d0 and fin is not None:
        raise ErreurConversion("La fin doit être après le début.")
    longueur = max((d1 or 0) - d0, 0.001)
    sans_son = sans_son or not info["audio"]
    taille_max = taille_max if fam == "video" else None

    entree = [_exiger("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
              "-progress", "pipe:1", "-nostats"]
    if debut:
        entree += ["-ss", f"{debut:.3f}"]
    entree += ["-i", str(src)]
    if fin is not None:
        entree += ["-t", f"{fin - d0:.3f}"]

    audio_k = 0 if sans_son else 128
    if taille_max:
        debit = _debit_video(taille_max, longueur, audio_k)
        if debit < 150 and not sans_son:
            audio_k = 64
            debit = _debit_video(taille_max, longueur, audio_k)
        if debit < 150:
            raise ErreurConversion(
                f"Impossible de faire tenir {ecrire_temps(longueur)} de vidéo dans {taille_max:g} Mo. "
                "Choisis un extrait plus court ou une taille plus grande.")

    def construire(debit_video: Optional[float]) -> list[str]:
        cmd = list(entree)
        if fam == "audio":
            cmd += ["-vn", "-map", "0:a:0", "-map_metadata", "0"]
            if volume:
                cmd += ["-af", LOUDNORM, "-ar", "44100" if format == "mp3" else "48000"]
            cmd += {
                "mp3": ["-c:a", "libmp3lame", "-b:a", f"{qualite}k"],
                "m4a": ["-c:a", "aac", "-b:a", f"{qualite}k", "-movflags", "+faststart"],
                "opus": ["-c:a", "libopus", "-b:a", f"{qualite}k"],
                "flac": ["-c:a", "flac"],
                "wav": ["-c:a", "pcm_s16le"],
            }[format]
        elif fam == "video":
            hauteur = None if qualite == "max" else int(qualite)
            if debit_video:  # une taille limite impose aussi une définition raisonnable
                plafond = 480 if debit_video < 600 else 720 if debit_video < 1400 else 1080 if debit_video < 3000 else None
                if plafond and (hauteur is None or hauteur > plafond):
                    hauteur = plafond
            reduire = hauteur is not None and (info["hauteur"] or 0) > hauteur
            codecs_ok = COPIE_POSSIBLE.get(format, set())
            copier = (copie and not reduire and debut is None and fin is None and not debit_video
                      and format in COPIE_POSSIBLE and (codecs_ok is None or info.get("vcodec") in codecs_ok))
            cmd += ["-map", "0:v:0", "-map_metadata", "0"]
            if not sans_son:
                cmd += ["-map", "0:a:0?"]
            if sous_titres and format != "webm":
                cmd += ["-map", "0:s?", "-c:s", "copy" if format == "mkv" else "mov_text"]
            if copier:
                cmd += ["-c:v", "copy"]
            else:
                if reduire:
                    cmd += ["-vf", f"scale=-2:{hauteur}"]
                if format == "webm":
                    cmd += ["-c:v", "libvpx-vp9", "-row-mt", "1", "-deadline", "good", "-cpu-used", "4"]
                    cmd += ["-b:v", f"{debit_video:.0f}k"] if debit_video else ["-crf", "32", "-b:v", "0"]
                else:
                    cmd += ["-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p"]
                    cmd += (["-b:v", f"{debit_video:.0f}k", "-maxrate", f"{debit_video * 1.4:.0f}k",
                             "-bufsize", f"{debit_video * 2:.0f}k"] if debit_video else ["-crf", "20"])
            if sans_son:
                cmd += ["-an"]
            else:
                ac = "libopus" if format == "webm" else "aac"
                if volume:
                    cmd += ["-af", LOUDNORM, "-ar", "48000", "-c:a", ac, "-b:a", f"{audio_k or 192}k"]
                elif copier and info.get("acodec") in ({"aac", "mp3", "alac"} if format != "mkv" else {info.get("acodec")}):
                    cmd += ["-c:a", "copy"]
                else:
                    cmd += ["-c:a", ac, "-b:a", f"{audio_k if taille_max else (128 if format == 'webm' else 192)}k"]
            if format in ("mp4", "mov"):
                cmd += ["-movflags", "+faststart"]
        else:  # gif
            largeur = int(qualite)
            cmd += ["-filter_complex",
                    f"[0:v]fps=12,scale='min({largeur},iw)':-2:flags=lanczos,split[a][b];"
                    f"[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4",
                    "-an", "-loop", "0"]
        cmd.append(str(sortie))
        return cmd

    def lancer(cmd: list[str], etape: str, debut_pct: float, fin_pct: float):
        def ligne_cb(ligne: str):
            if ligne.startswith("out_time_us=") or ligne.startswith("out_time_ms="):
                try:
                    secondes = int(ligne.split("=", 1)[1]) / 1_000_000
                except ValueError:
                    return
                if rappel:
                    pct = min(secondes / longueur * 100, 99.5)
                    rappel(debut_pct + (fin_pct - debut_pct) * pct / 100, etape, {})

        if rappel:
            rappel(debut_pct, etape, {})
        try:
            code, erreurs = _suivre(_popen(cmd), arret, ligne_cb)
        except Annulee:
            sortie.unlink(missing_ok=True)
            raise
        if code != 0 or not sortie.is_file():
            sortie.unlink(missing_ok=True)
            raise ErreurConversion(message_erreur(erreurs or "La conversion a échoué."))

    debit = _debit_video(taille_max, longueur, audio_k) if taille_max else None
    lancer(construire(debit), "Conversion", 0, 100 if not taille_max else 90)
    if taille_max and sortie.stat().st_size > taille_max * 1024 * 1024:
        # un seul nouvel essai, avec un débit réduit d'après la taille obtenue
        ratio = taille_max * 1024 * 1024 / sortie.stat().st_size
        lancer(construire(debit * ratio * 0.9), "Compression", 90, 100)
        if sortie.stat().st_size > taille_max * 1024 * 1024:
            taille = sortie.stat().st_size / 1024 / 1024
            sortie.unlink(missing_ok=True)
            raise ErreurConversion(f"Le fichier fait encore {taille:.1f} Mo, au-dessus de {taille_max:g} Mo. "
                                   "Choisis un extrait plus court ou une taille plus grande.")
    return sortie


def _ranger(faits: list[Path], dossier: Path, base: str, format: str) -> Path:
    """Déplace le résultat à destination : un fichier, ou un dossier quand il y en a plusieurs."""
    if len(faits) == 1:
        final = chemin_libre(dossier / f"{base}.{format}")
        shutil.move(str(faits[0]), str(final))
        return final
    final, i = dossier / base, 2
    while final.exists():
        final, i = dossier / f"{base} ({i})", i + 1
    final.mkdir()
    for f in faits:
        shutil.move(str(f), str(final / f.name))
    return final


def convertir(source: str | Path | list, format: str = "mp4", qualite: Optional[str] = None,
              dossier: Optional[str | Path] = None, debut=None, fin=None,
              nom: Optional[str] = None, modele_nom: str = "%(title).170B",
              rappel: Optional[Rappel] = None, arret: Optional[threading.Event] = None,
              sans_son: bool = False, sous_titres: bool = False, volume: bool = False,
              taille_max: Optional[float] = None, pochette: bool = True, cote_max: Optional[int] = None) -> Path:
    """Convertit un lien ou un fichier local. Renvoie le chemin du fichier créé.

    Quand il y a plusieurs fichiers créés (pages d'un PDF en images, feuilles d'un classeur en CSV),
    ils sont rangés dans un dossier, et c'est le chemin de ce dossier qui est renvoyé.

    source     : un lien, un fichier, ou une liste d'images et de documents à réunir en un seul PDF
    format     : une clé de FORMATS (mp4, mp3, gif, jpg, png, pdf, docx, xlsx…)
    qualite    : hauteur vidéo ('max', '1080', '720'…), débit audio ('320', '192'…), largeur GIF,
                 qualité d'image ('95', '88', '70'), séparateur CSV ('point-virgule', 'virgule')
    debut/fin  : pour garder un extrait, en secondes ou '1:30'
    nom        : nom du fichier créé, sans extension (sinon le titre de la vidéo)
    sans_son   : vidéo muette
    sous_titres: ajoute les sous-titres (français ou anglais) quand le lien en propose
    volume     : égalise le volume (norme des plateformes de streaming, -14 LUFS)
    taille_max : taille maximale en Mo d'une vidéo, d'un JPG, d'un WEBP ou d'un AVIF (ex. 10 pour Discord)
    cote_max   : plus grand côté d'une image, en pixels (ex. 1920) ; une image plus petite n'est pas agrandie
    pochette   : intègre la miniature et les infos dans un MP3, M4A ou FLAC
    rappel     : fonction(progression 0-100, étape, détails) appelée pendant le travail
    arret      : threading.Event ; le lever annule la conversion
    """
    format = format.lower().lstrip(".")
    if format not in FORMATS:
        raise ErreurConversion(f"Format inconnu : {format}. Formats possibles : {', '.join(FORMATS)}")
    fam = FORMATS[format]["famille"]
    qualites = [q for q, _ in FORMATS[format]["qualites"]]
    qualite = str(qualite) if qualite else FORMATS[format]["defaut"]
    if qualite not in qualites:
        raise ErreurConversion(f"Qualité « {qualite} » impossible en {format.upper()}. Choix : {', '.join(qualites)}")
    debut, fin = lire_temps(debut), lire_temps(fin)
    if debut is not None and fin is not None and fin <= debut:
        raise ErreurConversion("La fin doit être après le début.")
    if debut == 0:
        debut = None
    try:
        taille_max = float(taille_max) if taille_max else None
    except (TypeError, ValueError):
        raise ErreurConversion(f"Taille maximale illisible : {taille_max}") from None
    if fam != "video":
        sans_son = sous_titres = False
        if format not in ("jpg", "webp", "avif"):
            taille_max = None
    sources = [str(s) for s in source] if isinstance(source, (list, tuple)) else [str(source)]
    if not sources:
        raise ErreurConversion("Aucun fichier à convertir.")
    for s in sources:
        genre = "video" if est_lien(s) else nature(s)
        if not est_lien(s) and not Path(s).is_file():
            raise ErreurConversion(f"Fichier introuvable : {s}")
        if format not in SORTIES[genre]:
            raise ErreurConversion(f"On ne peut pas transformer {NOMS_NATURE[genre]} en {FORMATS[format]['nom']}. "
                                   f"Formats possibles : {', '.join(FORMATS[f]['nom'] for f in SORTIES[genre])}.")
    if len(sources) > 1 and format != "pdf":
        raise ErreurConversion("Seul le format PDF peut réunir plusieurs fichiers.")
    source = sources[0]
    dossier = Path(dossier) if dossier else dossier_par_defaut()
    try:
        dossier.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ErreurConversion(f"Impossible de créer le dossier {dossier} : {e.strerror}") from None

    (DONNEES / "temp").mkdir(parents=True, exist_ok=True)
    travail = Path(tempfile.mkdtemp(prefix="conv-", dir=DONNEES / "temp"))
    options = dict(sans_son=sans_son, volume=volume, taille_max=taille_max, sous_titres=sous_titres)
    try:
        if fam in ("image", "document"):
            import fichiers
            faits = fichiers.convertir([Path(s) for s in sources], format, qualite, travail, rappel, arret,
                                       cote_max=int(cote_max) if cote_max else None, taille_max=taille_max)
            base = nom_sur(nom) if nom else nom_sur(Path(source).stem) + (f" et {len(sources) - 1} de plus" if len(sources) > 1 else "")
            final = _ranger(faits, dossier, base, format)
            if rappel:
                rappel(100, "Terminé", {})
            return final
        suffixe = _suffixe_extrait(debut, fin)
        if est_lien(str(source)):
            modele = nom or modele_nom
            deux_temps = (format in ("mov", "gif") or (fam == "video" and (sans_son or volume or taille_max))
                          or (fam == "audio" and volume and format in ("m4a", "opus")))
            if not deux_temps:
                fichier = _telecharger(str(source), format, qualite, travail, debut, fin, modele, rappel, arret,
                                       sous_titres=sous_titres, pochette=pochette, volume=volume)
                if fichier.suffix.lower() != f".{format}":  # ex. un webm fusionné en mkv
                    fichier = _convertir_fichier(fichier, format, qualite, travail / f"{fichier.stem}.conv.{format}",
                                                 None, None, _plage(rappel, 93, 100), arret, sous_titres=sous_titres)
            elif fam == "audio":
                brut = _telecharger(str(source), format, qualite, travail, debut, fin, modele,
                                    _plage(rappel, 0, 70), arret, pochette=False)
                fichier = _convertir_fichier(brut, format, qualite, travail / f"{brut.stem}.conv.{format}",
                                             None, None, _plage(rappel, 70, 100), arret, volume=True)
            else:
                qualite_dl = "720" if format == "gif" else qualite
                brut = _telecharger(str(source), "mkv" if sous_titres else "mp4", qualite_dl, travail, debut, fin,
                                    modele, _plage(rappel, 0, 60), arret, sous_titres=sous_titres and format != "gif")
                fichier = _convertir_fichier(brut, format, qualite, travail / f"{brut.stem}.conv.{format}",
                                             None, None, _plage(rappel, 60, 100), arret, copie=True, **options)
            base = fichier.name.split(".conv.")[0] if ".conv." in fichier.name else fichier.stem
            base = nom_sur(nom) if nom else nom_sur(base)
            final = chemin_libre(dossier / f"{base}{suffixe}.{format}")
        else:
            src = Path(source)
            base = nom_sur(nom) if nom else nom_sur(src.stem)
            final = chemin_libre(dossier / f"{base}{suffixe}.{format}")
            fichier = _convertir_fichier(src, format, qualite, travail / f"sortie.{format}", debut, fin,
                                         rappel, arret, **options)
        shutil.move(str(fichier), str(final))
        if rappel:
            rappel(100, "Terminé", {})
        return final
    finally:
        shutil.rmtree(travail, ignore_errors=True)
