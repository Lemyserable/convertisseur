"""Ouvre le convertisseur dans le navigateur. À lancer avec « Lancer le convertisseur.bat » ou un raccourci.
Fermer l'onglet arrête l'outil dès que les conversions en cours sont finies."""
import sys
import traceback
from pathlib import Path

RACINE = Path(__file__).resolve().parent
sys.path.insert(0, str(RACINE))


def prevenir(message: str) -> None:
    """Affiche une fenêtre Windows : sans console, une erreur passerait inaperçue."""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "Convertisseur", 0x10)
    except Exception:
        pass


try:
    if sys.version_info < (3, 10):
        prevenir("Le convertisseur a besoin de Python 3.10 ou plus récent.\n"
                 "Télécharge-le sur https://www.python.org/downloads/")
        sys.exit(1)
    import serveur
    serveur.demarrer(ouvrir="--sans-navigateur" not in sys.argv,
                     port=int(next((a.split("=")[1] for a in sys.argv if a.startswith("--port=")), serveur.PORT)))
except SystemExit:
    raise
except Exception:
    journal = RACINE / "donnees" / "erreur.log"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text(traceback.format_exc(), encoding="utf-8")
    prevenir("Le convertisseur n'a pas pu démarrer.\n\n"
             f"{traceback.format_exc(limit=1).strip().splitlines()[-1]}\n\n"
             f"Détails enregistrés dans :\n{journal}")
    sys.exit(1)
