<img src="ui/logo.svg" width="72" alt="">

# Convertisseur

Un convertisseur personnel pour Windows : liens vidéo, vidéos, sons, images et documents. Tout se passe sur
ton ordinateur : aucun fichier n'est envoyé sur un site.

![L'écran des conversions : une photo, un PDF et un document Word réunis en un seul PDF](docs/conversions.png)

| Tu as | Tu obtiens |
| --- | --- |
| Un lien (YouTube, Vimeo, TikTok, Instagram, X, SoundCloud et environ 1 800 autres sites) ou une vidéo | MP4, MKV, WEBM, MOV, GIF, ou le son en MP3, M4A, WAV, FLAC, OPUS |
| Un son | MP3, M4A, WAV, FLAC, OPUS |
| Une image (JPG, PNG, WEBP, AVIF, HEIC, SVG, TIFF, BMP, ICO) | JPG, PNG, WEBP, AVIF, TIFF, ICO, PDF |
| Un PDF | Word, TXT, ou une image par page (JPG, PNG, WEBP, TIFF) |
| Un document (Word, ODT, RTF, TXT, Markdown, HTML) | PDF, Word, ODT, TXT, HTML |
| Un tableau (Excel, ODS, CSV) | PDF, Excel, CSV |
| Une présentation (PowerPoint, ODP) | PDF, ou une image par diapositive |

À utiliser pour tes propres vidéos ou du contenu que tu as le droit de télécharger.

## Installer

Il faut Windows 10 ou 11.

1. Clique sur **Code → Download ZIP** en haut de cette page, puis décompresse le ZIP où tu veux.
2. Double-clique sur **`Installer.bat`**. Il installe ce qui manque avec winget, l'installateur de Windows :
   Python, yt-dlp et ffmpeg, puis LibreOffice si tu le souhaites (seulement pour Word, Excel et PowerPoint).
3. Double-clique sur **`Lancer le convertisseur.bat`**. Le premier lancement ajoute deux modules Python.
4. Clique sur **Créer les raccourcis** : il s'ouvrira ensuite depuis le Bureau ou le menu Démarrer.

Windows peut afficher « Windows a protégé votre ordinateur » parce que les fichiers viennent d'Internet : clique
sur **Informations complémentaires**, puis **Exécuter quand même**. Les deux `.bat` sont de simples fichiers
texte, tu peux les lire avant.

<details>
<summary>Installer à la main</summary>

```powershell
winget install Python.Python.3.13
winget install yt-dlp.yt-dlp
winget install Gyan.FFmpeg
winget install TheDocumentFoundation.LibreOffice
```

Python 3.10 ou plus récent convient. Les modules sont dans `requirements.txt`
(`py -3 -m pip install -r requirements.txt`).
</details>

## Utiliser

Le convertisseur s'ouvre dans ton navigateur, à l'adresse `http://127.0.0.1:8765`, accessible seulement depuis
ton ordinateur. Fermer l'onglet l'arrête une fois les conversions finies.

En cas d'erreur au démarrage, une fenêtre l'affiche et le détail est enregistré dans `donnees/erreur.log`.
N'ouvre pas `ui/index.html` ni `Convertisseur.pyw` directement : passe par le lanceur ou le raccourci.

## Ce qu'il sait faire

- **Ajouter** : coller un ou plusieurs liens (bouton **Coller** ou Ctrl+V n'importe où), une playlist entière,
  choisir des fichiers ou les déposer dans la fenêtre.
- **Renommer** : clique sur le nom d'un élément avant de convertir.
- **Format et qualité** : la qualité proposée s'adapte au format ; WAV et FLAC sont toujours sans perte.
  Si tu demandes plus que la source (1080p pour une vidéo en 720p), il te le signale.
- **Un format par élément** : avec plusieurs éléments, chacun peut avoir son propre format et sa qualité
  (un en MP4, un autre en MP3). Les autres suivent le choix général.
- **Extrait** : ne garder qu'un passage, de `1:30` à `2:10` par exemple.
- **Options** :
  - *Sous-titres* (français ou anglais, intégrés à la vidéo quand le lien en propose) ;
  - *Sans le son* ;
  - *Volume égalisé* (même niveau sonore d'un fichier à l'autre) ;
  - *Taille maximale* (de 1 à 500 Mo, 10 pour Discord) pour une vidéo ou une image : la qualité est ajustée ;
  - *Dimensions* maximales d'une image, sans jamais l'agrandir ;
  - *Réunir en un seul PDF* : photos, PDF et documents mis bout à bout, dans l'ordre de la liste ;
  - *Pochette et infos* dans les MP3, M4A et FLAC.
- **File** : progression dans l'onglet du navigateur, annuler, réessayer, tout annuler, relancer les échecs,
  « Lire » et « Afficher » dans l'explorateur.
- **Quand tout est fini** : notification Windows et, si tu veux, ouverture du dossier de destination.
- **Réglages** : dossier de destination (`Téléchargements\Convertisseur` par défaut), nom des fichiers,
  nombre de conversions en même temps, raccourcis, mise à jour de yt-dlp en un clic.

## Depuis un terminal

```powershell
cd "<ce dossier>"
python convertir.py "https://www.youtube.com/watch?v=..." -f mp3
python convertir.py "C:\Vidéos\clip.mov" -f mp4 -q 720
python convertir.py "https://youtu.be/..." -f mp4 --debut 1:30 --fin 2:10 -o "D:\Montage"
python convertir.py "https://youtu.be/..." -f mp4 --taille-max 10 --nom "Pour Discord"
python convertir.py photo.heic -f jpg --cote-max 1920
python convertir.py rapport.docx -f pdf
python convertir.py page1.jpg page2.jpg annexe.pdf -f pdf --reunir --nom "Dossier complet"
python convertir.py --formats
```

Options : `--nom`, `--cote-max <px>`, `--reunir`, `--taille-max <Mo>`, `--sans-son`, `--sous-titres`, `--volume`, `--sans-pochette`.
Le chemin de chaque fichier créé est écrit sur sa propre ligne ; `--json` donne un résultat structuré.

## Depuis un script Python

```python
import sys
sys.path.insert(0, r"<ce dossier>")
from moteur import convertir

chemin = convertir("https://www.youtube.com/watch?v=...", format="mp3", qualite="320", volume=True)
```

Une liste de fichiers avec `format="pdf"` les réunit. Quand il y a plusieurs résultats (pages d'un PDF en
images, feuilles d'un classeur en CSV), ils sont rangés dans un dossier, et c'est son chemin qui est renvoyé.

Autres paramètres : `cote_max`, `dossier`, `debut`, `fin`, `nom`, `taille_max`, `sans_son`, `sous_titres`, `pochette`,
`rappel` (fonction appelée avec la progression) et `arret` (un `threading.Event` pour annuler).

## Avec Claude

Donne ce dossier à Claude avec un lien (« convertis ce lien en MP3 ») : il lance `convertir.py` pour toi.

## Fichiers

| Fichier | Rôle |
| --- | --- |
| `Installer.bat` | Installe Python, yt-dlp, ffmpeg et, au choix, LibreOffice |
| `Lancer le convertisseur.bat` | Ouvre le convertisseur |
| `Convertisseur.pyw` | Démarrage sans fenêtre noire, appelé par le lanceur et les raccourcis |
| `convertir.py` | La commande pour le terminal et les autres projets |
| `moteur.py` | Le moteur (téléchargement, conversion, extraits, options) |
| `fichiers.py` | Les images et les documents |
| `pages_pdf.ps1` | Dessine les pages d'un PDF avec le lecteur intégré à Windows |
| `requirements.txt` | Les deux modules Python installés au premier lancement |
| `taches.py` | La file d'attente, l'historique et les réglages |
| `serveur.py` | Le petit serveur local de l'interface, les raccourcis, la mise à jour |
| `ui/` | L'interface |
| `donnees/` | Créé à l'usage : historique, réglages, miniatures, journal d'erreur |

## Si un lien ne marche plus

YouTube change souvent. Dans **Réglages → Outils**, clique sur **Mettre à jour yt-dlp**
(ou dans un terminal : `winget upgrade yt-dlp.yt-dlp`).

## Limites

- Windows seulement.
- Un PDF transformé en Word reste modifiable, mais sa mise en page peut bouger.
- Un PDF scanné est une image : il n'en sort pas de texte.
- Une image animée (WEBP) donne sa première image.
- Un PDF ou un document protégé par un mot de passe est refusé.

## Droits et vie privée

- Utilise-le pour tes propres vidéos ou pour du contenu que tu as le droit de télécharger. Il ne contourne ni
  abonnement, ni verrou anticopie.
- Il se connecte à Internet pour les liens que tu lui donnes, pour les mises à jour que tu lances, et pour
  charger la police de l'interface depuis Google Fonts.

## Licence

[MIT](LICENSE). Le convertisseur s'appuie sur [yt-dlp](https://github.com/yt-dlp/yt-dlp),
[ffmpeg](https://ffmpeg.org), [LibreOffice](https://www.libreoffice.org), [Pillow](https://python-pillow.org)
et [pypdf](https://github.com/py-pdf/pypdf), installés séparément et sous leurs propres licences.
