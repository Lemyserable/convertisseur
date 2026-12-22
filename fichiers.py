"""Images et documents : photos, PDF, Word, Excel, PowerPoint… appelé par moteur.convertir().

Images    : Pillow, avec ffmpeg pour les photos HEIC d'iPhone et Edge ou Chrome pour les SVG.
Documents : LibreOffice, sans fenêtre. Les pages d'un PDF sont dessinées par Windows lui-même.
"""
from __future__ import annotations

import csv
import html
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

import moteur
from moteur import Annulee, ErreurConversion, SANS_FENETRE

try:
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 500_000_000
except ImportError:
    Image = ImageOps = None
try:
    import pypdf
except ImportError:
    pypdf = None

MO = 1024 * 1024
RESOLUTION_PAGES = 200          # points par pouce des pages transformées en images
LONGUEUR_A4 = 11.69             # en pouces : le grand côté d'une photo mise en PDF

FORMATS_PIL = {"jpg": "JPEG", "png": "PNG", "webp": "WEBP", "avif": "AVIF", "tiff": "TIFF", "ico": "ICO"}


def _exiger_module(module, nom: str):
    if module is None:
        raise ErreurConversion(f"Il manque {nom}. Relance « Lancer le convertisseur.bat », ou tape : "
                               "python -m pip install -r requirements.txt")


def _verifier(arret: Optional[threading.Event]):
    if arret is not None and arret.is_set():
        raise Annulee()


def _executer(cmd: list[str], arret=None, delai: float = 60, env: Optional[dict] = None, ligne_cb=None) -> str:
    """Lance un programme, le ferme (avec ses enfants) s'il traîne ou si on annule."""
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", creationflags=SANS_FENETRE,
                            env={**os.environ, **(env or {})})
    lignes: list[str] = []

    def lire():
        for l in proc.stdout:
            lignes.append(l)
            if ligne_cb:
                ligne_cb(l.strip())

    t = threading.Thread(target=lire, daemon=True)
    t.start()
    limite = time.time() + delai
    while proc.poll() is None:
        annule = arret is not None and arret.is_set()
        if annule or time.time() > limite:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                           stdin=subprocess.DEVNULL, creationflags=SANS_FENETRE)
            if annule:
                raise Annulee()
            raise ErreurConversion("La conversion a pris trop de temps et a été arrêtée.")
        time.sleep(0.05)
    t.join(timeout=2)
    return "".join(lignes)


# --------------------------------------------------------------------------- lire une image

def _navigateur() -> Optional[str]:
    for base in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        racine = os.environ.get(base)
        for fin in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            if racine and (Path(racine) / fin).is_file():
                return str(Path(racine) / fin)
    return None


def _taille_svg(texte: str) -> tuple[float, float]:
    balise = re.search(r"<svg\b[^>]*>", texte, re.S | re.I)
    if not balise:
        raise ErreurConversion("Ce fichier SVG est illisible.")

    def nombre(attribut):
        m = re.search(rf'\s{attribut}\s*=\s*["\']\s*([\d.]+)\s*(px)?\s*["\']', balise.group(0), re.I)
        return float(m.group(1)) if m else 0.0

    l, h = nombre("width"), nombre("height")
    vue = re.search(r'viewBox\s*=\s*["\']([^"\']+)', balise.group(0), re.I)
    if vue:
        v = [float(x) for x in re.findall(r"-?[\d.]+(?:e-?\d+)?", vue.group(1))]
        if len(v) == 4 and v[2] > 0 and v[3] > 0:
            l, h = (l or (h * v[2] / v[3] if h else v[2])), (h or (l * v[3] / v[2] if l else v[3]))
    return (l or 300), (h or 150)


def _lire_svg(src: Path, travail: Path, cote: int, arret) -> "Image.Image":
    nav = _navigateur()
    if not nav:
        raise ErreurConversion("Il faut Edge ou Chrome pour convertir un SVG.")
    l, h = _taille_svg(src.read_text(encoding="utf-8", errors="replace"))
    echelle = cote / max(l, h)
    l, h = max(1, round(l * echelle)), max(1, round(h * echelle))
    # la balise <img> empêche un SVG d'exécuter des scripts ou de charger autre chose
    page, sortie = travail / "svg.html", travail / "svg.png"
    page.write_text(f'<!DOCTYPE html><meta charset="utf-8"><style>*{{margin:0}}img{{display:block;width:{l}px;height:{h}px}}'
                    f'</style><img src="{html.escape(src.resolve().as_uri())}">', encoding="utf-8")
    _executer([nav, "--headless", "--disable-gpu", f"--user-data-dir={travail / 'navigateur'}", "--hide-scrollbars",
               "--no-first-run", "--force-device-scale-factor=1", "--default-background-color=00000000",
               f"--window-size={l},{h}", f"--screenshot={sortie}", page.resolve().as_uri()], arret, 40)
    if not sortie.is_file():
        raise ErreurConversion("Ce fichier SVG n'a pas pu être dessiné.")
    with Image.open(sortie) as im:
        im.load()
        return im.copy()


def ouvrir_image(src: Path, travail: Path, arret=None, cote_svg: int = 2048) -> list["Image.Image"]:
    """Les images du fichier : une seule, sauf pour un TIFF de plusieurs pages."""
    _exiger_module(Image, "Pillow")
    ext = src.suffix.lower()
    if ext == ".svg":
        return [_lire_svg(src, travail, cote_svg, arret)]
    if ext in (".heic", ".heif"):
        png = travail / "heic.png"
        _executer([moteur._exiger("ffmpeg"), "-v", "error", "-nostdin", "-y", "-i", str(src),
                   "-frames:v", "1", str(png)], arret, 60)
        if not png.is_file():
            raise ErreurConversion("Cette photo HEIC n'a pas pu être lue. Mets ffmpeg à jour : winget upgrade Gyan.FFmpeg")
        src, ext = png, ".png"
    try:
        with Image.open(src) as im:
            images = []
            for i in range(getattr(im, "n_frames", 1) if ext in (".tif", ".tiff") else 1):
                if i:
                    im.seek(i)
                im.load()
                images.append(ImageOps.exif_transpose(im) if i == 0 else im.copy())
            return images
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise ErreurConversion("Cette image est illisible ou abîmée.") from None


# --------------------------------------------------------------------------- écrire une image

def _preparer(im: "Image.Image", format: str) -> "Image.Image":
    if im.mode.startswith("I") or im.mode == "F":   # 16 bits par point : on ramène à 8
        maxi = im.getextrema()[1]
        im = im.convert("I").point(lambda v: v * (1 / 256 if maxi > 255 else 1)).convert("L")
    transparente = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
    if format in ("jpg", "pdf"):                    # pas de transparence : fond blanc
        if transparente:
            rgba = im.convert("RGBA")
            fond = Image.new("RGB", im.size, "white")
            fond.paste(rgba, mask=rgba.getchannel("A"))
            return fond
        return im if im.mode in ("RGB", "L") else im.convert("RGB")
    if im.mode in ("RGB", "RGBA", "L"):
        return im
    return im.convert("RGBA" if transparente else "RGB")


def ecrire_image(im: "Image.Image", cible: Path, format: str, qualite: str,
                 cote_max: Optional[int] = None, taille_max: Optional[float] = None) -> Path:
    infos = {}
    if im.info.get("icc_profile") and im.mode != "CMYK":
        infos["icc_profile"] = im.info["icc_profile"]
    exif = im.getexif()
    if len(exif) and format in ("jpg", "webp", "avif", "png"):
        infos["exif"] = exif.tobytes()
    im = _preparer(im, format)
    if cote_max and max(im.size) > cote_max:
        im = im.copy()
        im.thumbnail((cote_max, cote_max), Image.LANCZOS)

    if format == "ico":
        cote = max(im.size)
        carre = Image.new("RGBA", (cote, cote), (0, 0, 0, 0))
        carre.paste(im.convert("RGBA"), ((cote - im.width) // 2, (cote - im.height) // 2))
        if cote < 256:
            carre = carre.resize((256, 256), Image.LANCZOS)
        carre.save(cible, "ICO", sizes=[(t, t) for t in (16, 24, 32, 48, 64, 128, 256)])
        return cible

    if format in ("png", "tiff"):
        opts = {"optimize": True} if format == "png" else {"compression": "tiff_lzw"}
        im.save(cible, FORMATS_PIL[format], **opts, **infos)
        return cible

    def enregistrer(image, q):
        opts = {"jpg": {"optimize": True, "progressive": True}, "webp": {"method": 5}, "avif": {"speed": 6}}[format]
        image.save(cible, FORMATS_PIL[format], quality=q, **opts, **infos)
        return cible.stat().st_size

    q = int(qualite)
    poids = enregistrer(im, q)
    if taille_max:
        while poids > taille_max * MO and q > 45:       # d'abord la compression…
            q = max(45, q - 8)
            poids = enregistrer(im, q)
        while poids > taille_max * MO and max(im.size) > 320:   # …puis les dimensions
            r = max(0.5, min(0.9, (taille_max * MO / poids) ** 0.5))
            im = im.resize((max(1, round(im.width * r)), max(1, round(im.height * r))), Image.LANCZOS)
            poids = enregistrer(im, max(q, 60))
        if poids > taille_max * MO:
            raise ErreurConversion(f"Impossible de faire tenir cette image dans {taille_max:g} Mo.")
    return cible


# --------------------------------------------------------------------------- PDF

def lire_pdf(src: Path):
    _exiger_module(pypdf, "pypdf")
    try:
        lecteur = pypdf.PdfReader(str(src))
        if lecteur.is_encrypted and not lecteur.decrypt(""):
            raise ErreurConversion("Ce PDF est protégé par un mot de passe : retire-le d'abord.")
        len(lecteur.pages)
        return lecteur
    except ErreurConversion:
        raise
    except Exception:
        raise ErreurConversion("Ce PDF est illisible ou protégé.") from None


def pages_pdf(src: Path, dossier: Path, rappel=None, arret=None, derniere: int = 0,
              resolution: int = RESOLUTION_PAGES) -> list[Path]:
    """Dessine chaque page en PNG (toutes, ou jusqu'à `derniere`)."""
    dossier.mkdir(parents=True, exist_ok=True)

    def ligne(l: str):
        m = re.match(r"page (\d+)/(\d+)", l)
        if m and rappel:
            rappel(int(m.group(1)) / int(m.group(2)) * 100, "Lecture des pages", {})

    sortie = _executer(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                        str(moteur.RACINE / "pages_pdf.ps1")], arret, 1800 if not derniere else 30,
                       {"PDF_SOURCE": str(src.resolve()), "PDF_SORTIE": str(dossier.resolve()),
                        "PDF_DERNIERE": str(derniere), "PDF_RESOLUTION": str(resolution)}, ligne)
    pages = sorted(dossier.glob("page-*.png"))
    if not pages:
        raise ErreurConversion("Ce PDF est protégé par un mot de passe." if "password" in sortie.lower()
                               else "Windows n'a pas réussi à lire les pages de ce PDF.")
    return pages


def reunir_pdf(pdfs: list[Path], cible: Path) -> Path:
    _exiger_module(pypdf, "pypdf")
    sortie = pypdf.PdfWriter()
    for p in pdfs:
        sortie.append(lire_pdf(p))
    with open(cible, "wb") as f:
        sortie.write(f)
    return cible


# --------------------------------------------------------------------------- LibreOffice

FILTRES = {
    ("texte", "pdf"): "pdf:writer_pdf_Export", ("texte", "docx"): "docx:MS Word 2007 XML", ("texte", "odt"): "odt:writer8",
    ("texte", "txt"): "txt:Text (encoded):UTF8", ("texte", "html"): "html:HTML (StarWriter):EmbedImages",
    ("tableur", "pdf"): "pdf:calc_pdf_Export", ("tableur", "xlsx"): "xlsx:Calc MS Excel 2007 XML",
    ("presentation", "pdf"): "pdf:impress_pdf_Export",
}


def trouver_libreoffice() -> Optional[str]:
    for base in ("ProgramFiles", "ProgramFiles(x86)"):
        p = Path(os.environ.get(base, "")) / "LibreOffice" / "program" / "soffice.exe"
        if p.is_file():
            return str(p)
    return shutil.which("soffice")


class _Place:
    """Un profil LibreOffice par conversion en cours : il ne gêne jamais celui de l'utilisateur."""

    def __enter__(self) -> Path:
        import msvcrt
        base = moteur.DONNEES / "libreoffice"
        base.mkdir(parents=True, exist_ok=True)
        while True:
            for n in range(1, 5):
                f = open(base / f"{n}.verrou", "a+")
                try:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    self.verrou = f
                    return base / f"profil-{n}"
                except OSError:
                    f.close()
            time.sleep(0.3)

    def __exit__(self, *_):
        self.verrou.close()


def libreoffice(src: Path, conversion: str, dossier: Path, arret=None, lecture: Optional[str] = None) -> list[Path]:
    programme = trouver_libreoffice()
    if not programme:
        raise ErreurConversion("LibreOffice (gratuit) est nécessaire pour les documents. "
                               "Installe-le avec : winget install TheDocumentFoundation.LibreOffice")
    dossier.mkdir(parents=True, exist_ok=True)
    with _Place() as profil:
        cmd = [programme, f"-env:UserInstallation={profil.resolve().as_uri()}", "--headless", "--norestore", "--nolockcheck"]
        if lecture:
            cmd.append(f"--infilter={lecture}")
        _executer(cmd + ["--convert-to", conversion, "--outdir", str(dossier), str(src)], arret, 240)
    fichiers = sorted(dossier.iterdir(), key=lambda p: p.stat().st_mtime)
    if not fichiers:
        raise ErreurConversion("LibreOffice n'a pas pu lire ce document : il est abîmé ou protégé par un mot de passe.")
    return fichiers


def _decoder(src: Path) -> str:
    brut = src.read_bytes()
    if brut[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return brut.decode("utf-16", errors="replace")
    try:
        return brut.decode("utf-8-sig")
    except UnicodeDecodeError:
        return brut.decode("cp1252", errors="replace")


def markdown_html(texte: str) -> str:
    """Le Markdown courant : titres, listes, gras, italique, liens, code, citations et tableaux."""
    def ligne(t: str) -> str:
        codes: list[str] = []
        t = re.sub(r"`([^`]+)`", lambda m: codes.append(html.escape(m.group(1))) or f"\0{len(codes) - 1}\0", t)
        t = html.escape(t, quote=False)
        t = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", t)
        t = re.sub(r"\[([^\]]+)\]\(([^)\s]+)[^)]*\)", lambda m: f'<a href="{html.escape(m.group(2))}">{m.group(1)}</a>', t)
        t = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: f"<b>{m.group(1) or m.group(2)}</b>", t)
        t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)\*(?!\w)|(?<!\w)_(?!\s)(.+?)_(?!\w)", lambda m: f"<i>{m.group(1) or m.group(2)}</i>", t)
        return re.sub(r"\0(\d+)\0", lambda m: f"<code>{codes[int(m.group(1))]}</code>", t)

    sortie, paragraphe, liste, code = [], [], None, None
    lignes = texte.replace("\r\n", "\n").split("\n")

    def fermer(avec_liste=True):
        nonlocal liste
        if paragraphe:
            sortie.append("<p>" + "<br>".join(paragraphe) + "</p>")
            paragraphe.clear()
        if avec_liste and liste:
            sortie.append(f"</{liste}>")
            liste = None

    i = 0
    while i < len(lignes):
        l = lignes[i]
        i += 1
        if code is not None:
            if l.strip().startswith("```"):
                sortie.append("<pre>" + html.escape("\n".join(code)) + "</pre>")
                code = None
            else:
                code.append(l)
            continue
        if l.strip().startswith("```"):
            fermer()
            code = []
            continue
        m = re.match(r"(#{1,6})\s+(.*?)\s*#*$", l)
        if m:
            fermer()
            sortie.append(f"<h{len(m[1])}>{ligne(m[2])}</h{len(m[1])}>")
        elif re.match(r"\s*([-*_])(\s*\1){2,}\s*$", l):
            fermer()
            sortie.append("<hr>")
        elif re.match(r"\s*([-*+]|\d+[.)])\s+", l):
            genre = "ol" if re.match(r"\s*\d", l) else "ul"
            fermer(liste != genre)
            if not liste:
                sortie.append(f"<{genre}>")
                liste = genre
            sortie.append("<li>" + ligne(re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", l)) + "</li>")
        elif l.lstrip().startswith(">"):
            fermer()
            sortie.append("<blockquote>" + ligne(l.lstrip()[1:].strip()) + "</blockquote>")
        elif "|" in l and i < len(lignes) and re.match(r"\s*\|?\s*:?-{2,}[-|:\s]*$", lignes[i]):
            fermer()
            cellules = lambda t: [ligne(c.strip()) for c in t.strip().strip("|").split("|")]
            sortie.append('<table border="1" cellpadding="4" cellspacing="0"><tr>' + "".join(f"<th>{c}</th>" for c in cellules(l)) + "</tr>")
            i += 1
            while i < len(lignes) and "|" in lignes[i]:
                sortie.append("<tr>" + "".join(f"<td>{c}</td>" for c in cellules(lignes[i])) + "</tr>")
                i += 1
            sortie.append("</table>")
        elif not l.strip():
            fermer()
        else:
            if liste:
                fermer()
            paragraphe.append(ligne(l.strip()))
    if code is not None:
        sortie.append("<pre>" + html.escape("\n".join(code)) + "</pre>")
    fermer()
    return "\n".join(sortie)


def _lecture_csv(src: Path, travail: Path) -> tuple[Path, str]:
    """Repère le séparateur, et garde en texte les colonnes à zéros en tête (téléphones, codes postaux)."""
    texte = _decoder(src)
    premieres = [l for l in texte.splitlines()[:50] if l.strip()]
    sep = "\t" if src.suffix.lower() == ".tsv" else max(";,\t|", key=lambda s: min((l.count(s) for l in premieres[:10]), default=0))
    en_texte = set()
    try:
        for ligne in csv.reader(texte.splitlines(), delimiter=sep):
            en_texte |= {i for i, v in enumerate(ligne, 1) if re.fullmatch(r"0\d+|\+?\d{16,}", v.strip())}
    except csv.Error:
        pass
    copie = travail / f"{moteur.nom_sur(src.stem)}.csv"
    copie.write_text(texte, encoding="utf-8", newline="")
    return copie, f"CSV:{ord(sep)},34,76,1,{'/'.join(f'{i}/2' for i in sorted(en_texte))},0,false,true,false"


def convertir_document(src: Path, nature: str, format: str, qualite: str, travail: Path, arret=None) -> list[Path]:
    ext, sortie, lecture = src.suffix.lower(), travail / "document", None
    if nature == "pdf":
        if format == "txt":
            texte = "\n\n".join((p.extract_text() or "").strip() for p in lire_pdf(src).pages).strip()
            if not texte:
                raise ErreurConversion("Ce PDF ne contient pas de texte : ses pages sont des images scannées.")
            cible = travail / "texte.txt"
            cible.write_text(texte + "\n", encoding="utf-8")
            return [cible]
        lire_pdf(src)       # repère un mot de passe avant d'appeler LibreOffice
        return libreoffice(src, FILTRES["texte", "docx"], sortie, arret, "writer_pdf_import")
    if ext in (".md", ".markdown", ".html", ".htm", ".txt"):
        texte = _decoder(src)
        if ext == ".txt":
            copie = travail / f"{moteur.nom_sur(src.stem)}.txt"
            copie.write_text(texte, encoding="utf-8", newline="")
            lecture = "Text (encoded):UTF8"
        else:
            if ext in (".md", ".markdown"):
                texte = markdown_html(texte)
            texte = re.sub(r"<meta[^>]*charset[^>]*>", "", texte, flags=re.I)
            copie = travail / f"{moteur.nom_sur(src.stem)}.html"
            tete = f'<meta charset="utf-8"><base href="{html.escape(src.resolve().parent.as_uri())}/">'
            if re.search(r"<head[^>]*>", texte, re.I):
                texte = re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + tete, texte, count=1, flags=re.I)
            else:
                texte = f"<html><head>{tete}</head><body>{texte}</body></html>"
            copie.write_text(texte, encoding="utf-8")
            lecture = "HTML (StarWriter)"
        src = copie
    elif ext in (".csv", ".tsv"):
        src, lecture = _lecture_csv(src, travail)
    if format == "csv":
        separateur = 44 if qualite == "virgule" else 59
        fichiers = libreoffice(src, f"csv:Text - txt - csv (StarCalc):{separateur},34,76,1,,0,false,true,false,false,false,-1",
                               sortie, arret, lecture)
        for f in fichiers:      # la marque UTF-8 évite les accents abîmés à l'ouverture dans Excel
            contenu = f.read_bytes()
            if not contenu.startswith(b"\xef\xbb\xbf"):
                f.write_bytes(b"\xef\xbb\xbf" + contenu)
        return fichiers
    return libreoffice(src, FILTRES[nature, format], sortie, arret, lecture)


# --------------------------------------------------------------------------- entrées du moteur

def vers_pdf(src: Path, nature: str, travail: Path, arret=None) -> Path:
    travail.mkdir(parents=True, exist_ok=True)
    if nature == "pdf":
        lire_pdf(src)
        return src
    if nature != "image":
        return convertir_document(src, nature, "pdf", "max", travail, arret)[0]
    pages = []
    for i, im in enumerate(ouvrir_image(src, travail, arret)):
        cible = travail / f"image-{i:04d}.pdf"
        im = _preparer(im, "pdf")
        im.save(cible, "PDF", resolution=max(im.size) / LONGUEUR_A4, quality=92)
        pages.append(cible)
    return pages[0] if len(pages) == 1 else reunir_pdf(pages, travail / "images.pdf")


def convertir(sources: list[Path], format: str, qualite: str, travail: Path, rappel=None, arret=None,
              cote_max: Optional[int] = None, taille_max: Optional[float] = None) -> list[Path]:
    """Renvoie les fichiers créés dans `travail` : plusieurs pour les pages d'un PDF ou les feuilles d'un classeur."""
    def avancer(pct, etape="Conversion", details=None):
        _verifier(arret)
        if rappel:
            rappel(pct, etape, details or {})

    avancer(5)
    if format == "pdf":
        pdfs = []
        for i, s in enumerate(sources):
            avancer(5 + 85 * i / len(sources), f"Fichier {i + 1} sur {len(sources)}" if len(sources) > 1 else "Conversion")
            pdfs.append(vers_pdf(s, moteur.nature(s), travail / f"source-{i:04d}", arret))
        if len(sources) == 1:
            if moteur.nature(sources[0]) == "pdf":
                raise ErreurConversion("Ce fichier est déjà un PDF.")
            return pdfs
        avancer(92, "Assemblage")
        return [reunir_pdf(pdfs, travail / "reunis.pdf")]

    src = sources[0]
    nature = moteur.nature(src)
    if format not in FORMATS_PIL:
        return convertir_document(src, nature, format, qualite, travail, arret)

    if nature == "image":
        images = ouvrir_image(src, travail, arret, cote_svg=cote_max or 2048)
    else:
        _exiger_module(Image, "Pillow")
        pdf = src
        if nature == "pdf":
            lire_pdf(src)
        else:
            pdf = vers_pdf(src, nature, travail / "pdf", arret)
        images = pages_pdf(pdf, travail / "pages", lambda p, e, d: avancer(10 + p * 0.5, e), arret)
    faits = []
    for i, im in enumerate(images, 1):
        avancer(60 + 38 * (i - 1) / len(images), f"Image {i} sur {len(images)}" if len(images) > 1 else "Conversion")
        cible = travail / f"page {i:0{len(str(len(images)))}d}.{format}"
        if isinstance(im, Path):
            with Image.open(im) as page:
                ecrire_image(page.convert("RGB"), cible, format, qualite, cote_max, taille_max)
        else:
            ecrire_image(im, cible, format, qualite, cote_max, taille_max)
        faits.append(cible)
    return faits


def analyser(src: Path, nature: str) -> dict:
    info = {"largeur": None, "hauteur": None, "pages": None}
    if nature == "image" and Image and src.suffix.lower() not in (".svg", ".heic", ".heif"):
        try:
            with Image.open(src) as im:
                info["largeur"], info["hauteur"] = im.size
                if im.getexif().get(274, 1) in (5, 6, 7, 8):    # photo prise en portrait
                    info["largeur"], info["hauteur"] = im.size[1], im.size[0]
        except (OSError, SyntaxError, ValueError):
            raise ErreurConversion("Cette image est illisible ou abîmée.") from None
    elif nature == "pdf" and pypdf:
        info["pages"] = len(lire_pdf(src).pages)
    return info


def miniature(src: Path, nature: str, cible: Path, travail: Path) -> bool:
    try:
        if nature == "image":
            im = ouvrir_image(src, travail, cote_svg=512)[0]
        elif nature == "pdf":
            im = Image.open(pages_pdf(src, travail, derniere=1, resolution=60)[0])
        else:
            return False
        im = _preparer(im, "jpg")
        im.thumbnail((480, 480), Image.LANCZOS)
        im.save(cible, "JPEG", quality=82)
        return True
    except (ErreurConversion, OSError, ValueError):
        return False
