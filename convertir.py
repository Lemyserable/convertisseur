"""Convertir en ligne de commande, sans ouvrir l'interface.

Exemples :
    python convertir.py "https://www.youtube.com/watch?v=..." -f mp3
    python convertir.py "C:\\Vidéos\\clip.mov" -f mp4 -q 720
    python convertir.py "https://youtu.be/..." -f mp4 --debut 1:30 --fin 2:10 -o "D:\\Montage"
    python convertir.py lien1 lien2 -f m4a --json
    python convertir.py photo.heic -f jpg --cote-max 1920
    python convertir.py rapport.docx -f pdf
    python convertir.py page1.jpg page2.jpg annexe.pdf -f pdf --reunir --nom "Dossier complet"

Le chemin de chaque fichier créé est écrit sur sa propre ligne (sortie standard) ;
la progression s'affiche sur la sortie d'erreur. Code de sortie 0 si tout a réussi.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import moteur  # noqa: E402
import taches  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="convertir",
        description="Convertit des liens vidéo (YouTube…), des vidéos, des sons, des images et des documents.")
    p.add_argument("sources", nargs="*", help="liens ou chemins de fichiers")
    p.add_argument("-f", "--format", default=None, help=", ".join(moteur.FORMATS))
    p.add_argument("-q", "--qualite", default=None, help="1080, 720… (vidéo) ; 320, 192… (son) ; 480… (GIF) ; 95, 88, 70 (image)")
    p.add_argument("-o", "--sortie", default=None, help="dossier de destination")
    p.add_argument("--debut", default=None, help="début de l'extrait, ex. 1:30")
    p.add_argument("--fin", default=None, help="fin de l'extrait, ex. 2:10")
    p.add_argument("--nom", default=None, help="nom du fichier créé, sans extension")
    p.add_argument("--taille-max", type=float, default=None, help="taille maximale en Mo d'une vidéo ou d'une image (ex. 10 pour Discord)")
    p.add_argument("--cote-max", type=int, default=None, help="plus grand côté d'une image, en pixels (ex. 1920)")
    p.add_argument("--reunir", action="store_true", help="réunit tous les fichiers dans un seul PDF")
    p.add_argument("--sans-son", action="store_true", help="vidéo muette")
    p.add_argument("--sous-titres", action="store_true", help="ajoute les sous-titres (français ou anglais) d'un lien")
    p.add_argument("--volume", action="store_true", help="égalise le volume")
    p.add_argument("--sans-pochette", action="store_true", help="n'intègre pas la miniature dans un MP3, M4A ou FLAC")
    p.add_argument("--json", action="store_true", help="écrit le résultat en JSON")
    p.add_argument("--formats", action="store_true", help="liste les formats et leurs qualités")
    a = p.parse_args(argv)

    if a.formats:
        for cle, f in moteur.FORMATS.items():
            print(f"{cle:5}  {f['famille']:9}  {', '.join(q for q, _ in f['qualites']):34}  {f['aide']}")
        return 0
    if not a.sources:
        p.print_help(sys.stderr)
        return 2

    reglages = {**taches.REGLAGES_DEFAUT, **taches._lire_json(taches.FICHIER_REGLAGES, {})}
    format = (a.format or reglages.get("format") or "mp4").lower()
    dossier = a.sortie or reglages.get("dossier")
    modele = taches.MODELES_NOM.get(reglages.get("nom"), taches.MODELES_NOM["titre"])

    # une playlist devient la liste de ses vidéos
    sources: list[str] = []
    for s in a.sources:
        if moteur.est_lien(s) and ("list=" in s or "/playlist" in s or "/sets/" in s) and "v=" not in s:
            try:
                info = moteur.analyser_lien(s)
                if info["type"] == "playlist":
                    print(f"Playlist « {info['titre']} » : {len(info['elements'])} vidéos", file=sys.stderr)
                    sources += [e["source"] for e in info["elements"] if e.get("source")]
                    continue
            except moteur.ErreurConversion as e:
                print(f"✖ {s}\n  {e}", file=sys.stderr)
        sources.append(s)

    if a.reunir and len(sources) > 1:
        if format != "pdf":
            print("--reunir ne marche qu'avec -f pdf.", file=sys.stderr)
            return 2
        sources = [sources]

    resultats = []
    for i, source in enumerate(sources, 1):
        prefixe = f"[{i}/{len(sources)}]" if len(sources) > 1 else ""
        dernier = {"txt": ""}

        def rappel(pct, etape, details):
            txt = f"\r{prefixe} {etape} {pct:5.1f} %"
            if details.get("vitesse") and "N/A" not in details["vitesse"]:
                txt += f"  {details['vitesse']}"
            if txt != dernier["txt"]:
                sys.stderr.write(txt.ljust(70))
                sys.stderr.flush()
                dernier["txt"] = txt

        try:
            chemin = moteur.convertir(source, format=format, qualite=a.qualite, dossier=dossier,
                                      debut=a.debut, fin=a.fin, modele_nom=modele, rappel=rappel,
                                      nom=a.nom if len(sources) == 1 else None, taille_max=a.taille_max,
                                      sans_son=a.sans_son, sous_titres=a.sous_titres, volume=a.volume,
                                      pochette=not a.sans_pochette, cote_max=a.cote_max)
            sys.stderr.write("\r" + " " * 70 + "\r")
            print(f"{prefixe} ✔ {chemin.name}".strip(), file=sys.stderr)
            resultats.append({"source": source, "ok": True, "fichier": str(chemin)})
            if not a.json:
                print(chemin, flush=True)
        except (moteur.ErreurConversion, moteur.Annulee) as e:
            sys.stderr.write("\r" + " " * 70 + "\r")
            print(f"{prefixe} ✖ {source}\n  {e}".strip(), file=sys.stderr)
            resultats.append({"source": source, "ok": False, "erreur": str(e)})
        except KeyboardInterrupt:
            print("\nArrêté.", file=sys.stderr)
            return 130

    if a.json:
        print(json.dumps(resultats if len(resultats) != 1 else resultats[0], ensure_ascii=False, indent=2))
    return 0 if all(r["ok"] for r in resultats) else 1


if __name__ == "__main__":
    sys.exit(main())
