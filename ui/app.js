/* Convertisseur — interface. Parle au serveur local (serveur.py) en JSON. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const GROUPES = [
  ["Vidéo", ["mp4", "mkv", "webm", "mov"]],
  ["Audio", ["mp3", "m4a", "wav", "flac", "opus"]],
  ["Animation", ["gif"]],
  ["Image", ["jpg", "png", "webp", "avif", "tiff", "ico"]],
  ["Document", ["pdf", "docx", "odt", "txt", "html"]],
  ["Tableau", ["xlsx", "csv"]],
];
// sans fichier dans la liste, on montre les formats du type choisi
const TYPES = {
  media: ["mp4", "mkv", "webm", "mov", "mp3", "m4a", "wav", "flac", "opus", "gif"],
  image: ["jpg", "png", "webp", "avif", "tiff", "ico", "pdf"],
  document: ["pdf", "docx", "odt", "txt", "html", "xlsx", "csv"],
};
const typeDe = (f) => (f === "pdf" ? "document" : Object.keys(TYPES).find((t) => TYPES[t].includes(f)));
const FORMAT_PAR_NATURE = { video: "mp4", audio: "mp3", image: "jpg", pdf: "docx", texte: "pdf", tableur: "pdf", presentation: "pdf" };

const S = {
  etat: null, revision: -1, filtre: "toutes", vue: "conversions",
  elements: [], format: "mp4", qualite: null, type: "media", horsLigne: false, ferme: false, connecte: false,
  actifsAvant: 0,
};
let compteurCle = 0;

/* ------------------------------------------------------------------ outils */
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf1 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const nf0 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });

function duree(s) {
  if (s == null || isNaN(s)) return null;
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`;
}
function taille(o) {
  if (o == null) return null;
  if (o < 1024 * 1024) return [nf0.format(Math.max(1, o / 1024)), "Ko"];
  if (o < 1024 ** 3) return [nf1.format(o / 1024 ** 2), "Mo"];
  return [nf1.format(o / 1024 ** 3), "Go"];
}
const tailleTexte = (o) => { const t = taille(o); return t ? `${t[0]} ${t[1]}` : null; };
const tiret = '<span class="unite" aria-label="non disponible">—</span>';

function heure(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), auj = new Date();
  const hm = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === auj.toDateString() ? `à ${hm}` : `le ${d.toLocaleDateString("fr-FR", { day: "numeric", month: "short" })} à ${hm}`;
}

function lireTemps(v) {
  v = String(v ?? "").trim().replace(",", ".");
  if (!v) return null;
  const morceaux = v.split(":");
  if (morceaux.length > 3 || morceaux.some((m) => m === "" || isNaN(Number(m)))) return NaN;
  return morceaux.reduce((t, m) => t * 60 + Number(m), 0);
}

const pluriel = (n, un, plusieurs) => `${n} ${n > 1 ? plusieurs : un}`;
const estLien = (t) => /^https?:\/\//i.test(t);
const extension = (t) => (/\.[a-z0-9]+$/i.exec(String(t)) || [""])[0].toLowerCase();
const estChemin = (t) => /^[a-z]:\\|^\\\\/i.test(t);

async function api(chemin, corps) {
  const opts = corps === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps) };
  const r = await fetch(chemin, opts);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.erreur || "Le convertisseur n'a pas répondu.");
  return d;
}

let minuteurToast;
function toast(texte, erreur = false, duree_ms = 3200) {
  const t = $("#toast");
  t.textContent = texte;
  t.className = "toast" + (erreur ? " neg" : "");
  t.hidden = false;
  clearTimeout(minuteurToast);
  if (duree_ms) minuteurToast = setTimeout(() => (t.hidden = true), duree_ms);
}

const formats = () => S.etat?.formats || {};
const famille = (f = S.format) => formats()[f]?.famille;
// dans la file, « PDF » suffit : la qualité n'est dite que lorsqu'il y avait un choix
const detailQualite = (f, q) => (famille(f) === "document" && f !== "csv" ? "" : ` · ${qualiteNom(f, q)}`);
const qualiteNom = (f, q) => (formats()[f]?.qualites.find((x) => x[0] === q) || [q, q])[1];
const preference = (cle, defaut) => { const v = localStorage.getItem("convertisseur." + cle); return v === null ? defaut : v === "1"; };
const retenir = (cle, v) => localStorage.setItem("convertisseur." + cle, v ? "1" : "0");

/* ------------------------------------------------------------------ connexion au convertisseur */
function horsService(raison) {
  S.connecte = false;
  for (const v of $$("[data-vue]")) v.hidden = true;
  $("#hors-service").hidden = false;
  $("#hors-service").classList.add("tout-de-suite");
  if (raison) $("#hors-service-raison").textContent = raison;
  document.title = "Convertisseur non lancé";
}

$("#reessayer-connexion").addEventListener("click", () => {
  if (location.protocol === "file:") location.href = "http://127.0.0.1:8765/";
  else location.reload();
});

function actif() {
  return S.elements.some((e) => e.statut === "analyse" || e.statut === "envoi") ||
    (S.etat?.taches || []).some((t) => t.statut === "attente" || t.statut === "travail") ||
    !S.etat?.outils || S.etat?.maj?.etat === "en cours";
}

let premier = true;
async function rafraichir() {
  if (S.ferme) return;
  try {
    const e = await api("/api/etat");
    if (!S.connecte && !premier) { location.reload(); return; }
    S.connecte = true;
    if (S.horsLigne) { S.horsLigne = false; $("#toast").hidden = true; }
    if (e.revision !== S.revision || premier || JSON.stringify(e.outils) !== JSON.stringify(S.etat?.outils)
        || JSON.stringify(e.maj) !== JSON.stringify(S.etat?.maj) || JSON.stringify(e.raccourcis) !== JSON.stringify(S.etat?.raccourcis)) {
      S.etat = e; S.revision = e.revision;
      if (premier) { initialiser(); router(); }
      premier = false;
      rendre();
    }
  } catch {
    if (premier) {
      horsService("Le convertisseur ne répond pas : il n'est pas lancé, ou il vient d'être fermé.");
    } else if (!S.horsLigne) {
      S.horsLigne = true;
      toast("Le convertisseur ne répond plus. Relance-le avec son raccourci ou « Lancer le convertisseur.bat », puis recharge la page.", true, 0);
    }
  } finally {
    setTimeout(rafraichir, actif() ? 700 : premier ? 3000 : 2500);
  }
}

function initialiser() {
  const r = S.etat.reglages;
  S.format = formats()[r.format] ? r.format : "mp4";
  S.type = typeDe(S.format);
  $("#formats").insertAdjacentHTML("beforeend", GROUPES.map(([nom, liste]) => `
    <div class="groupe-format"><span>${nom}</span>
      <div class="segmented" role="group" aria-label="${nom}">
        ${liste.map((f) => `<button type="button" data-format="${f}" aria-pressed="false" title="${esc(formats()[f].aide)}">${formats()[f].nom}</button>`).join("")}
      </div>
    </div>`).join(""));
  const o = r.options || {};
  for (const el of $$("[data-option]")) {
    const v = o[el.dataset.option];
    if (el.type === "checkbox") el.checked = !!v;
    else el.value = v ? String(v) : "";
  }
  $("#reglage-notif").checked = preference("notif", true);
  choisirFormat(S.format, false);
  rendreProjets();
}

/* ------------------------------------------------------------------ rendu général */
function rendre() {
  rendreShell();
  rendreFile();
  rendreReglages();
  rendreElements();
  notifier();
}

function rendreShell() {
  const r = S.etat.reglages;
  const dest = $("#dest-ouvrir");
  dest.textContent = r.dossier;
  dest.title = `Ouvrir ${r.dossier}`;
  const o = S.etat.outils;
  const v = (n) => (o[n]?.version ? `${n} ${o[n].version}` : `${n} introuvable`);
  $("#outils-resume").textContent = o ? `${v("yt-dlp")} · ${v("ffmpeg")}` : "Vérification des outils…";
  const taches = S.etat.taches.filter((t) => t.statut === "attente" || t.statut === "travail");
  $("#nav-compte").textContent = taches.length || "";
  // l'onglet montre l'avancement, et les barres du logo bougent tant que ça travaille
  const enTravail = taches.filter((t) => t.statut === "travail");
  document.body.classList.toggle("au-travail", enTravail.length > 0);
  const base = `${{ conversions: "Conversions", reglages: "Réglages", projets: "Pour tes projets" }[S.vue]} · Convertisseur`;
  document.title = enTravail.length
    ? `${Math.floor(enTravail.reduce((s, t) => s + (t.progression || 0), 0) / enTravail.length)} % · ${base}`
    : base;
  const rac = S.etat.raccourcis || {};
  $("#bandeau-raccourci").hidden = !("bureau" in rac) || rac.bureau || r.raccourci_masque;
}

/* une notification Windows quand la file se vide */
function notifier() {
  const enCours = S.etat.taches.filter((t) => t.statut === "attente" || t.statut === "travail").length;
  if (S.actifsAvant > 0 && enCours === 0) {
    const recents = S.etat.taches.filter((t) => t.fini && Date.now() / 1000 - t.fini < 600);
    const ok = recents.filter((t) => t.statut === "termine").length;
    const ko = recents.filter((t) => t.statut === "echec").length;
    if (ok + ko) {
      const texte = [ok ? pluriel(ok, "fichier prêt", "fichiers prêts") : null, ko ? pluriel(ko, "échec", "échecs") : null].filter(Boolean).join(", ");
      toast(`Conversions terminées : ${texte}.`, ko > 0 && !ok);
      if (preference("notif", true) && "Notification" in window && Notification.permission === "granted" && document.hidden) {
        const n = new Notification("Conversions terminées", { body: `${texte}\n${S.etat.reglages.dossier}`, icon: "icone.png" });
        n.onclick = () => { window.focus(); n.close(); };
      }
    }
  }
  S.actifsAvant = enCours;
}

/* ------------------------------------------------------------------ la file */
const FILTRES = {
  toutes: () => true,
  cours: (t) => t.statut === "attente" || t.statut === "travail",
  termine: (t) => t.statut === "termine",
  echec: (t) => t.statut === "echec",
};
const VIDES = {
  toutes: "Aucune conversion pour l'instant. Colle un lien ou dépose un fichier au-dessus.",
  cours: "Rien en cours. Les conversions lancées apparaissent ici.",
  termine: "Aucune conversion terminée pour l'instant.",
  echec: "Aucun échec.",
};

function rendreFile() {
  const toutes = S.etat.taches;
  for (const a of $$("#onglets [data-filtre]")) {
    const f = a.dataset.filtre;
    a.querySelector(".num").textContent = toutes.filter(FILTRES[f]).length;
    a.setAttribute("aria-selected", String(f === S.filtre));
  }
  const n = (st) => toutes.filter((t) => t.statut === st).length;
  const travail = n("travail"), attente = n("attente"), fini = toutes.filter((t) => t.statut === "termine");
  const morceaux = [];
  if (travail) morceaux.push(`${travail} en cours`);
  if (attente) morceaux.push(`${attente} en attente`);
  if (fini.length) {
    const total = fini.reduce((s, t) => s + (t.taille || 0), 0);
    morceaux.push(`${pluriel(fini.length, "terminée", "terminées")}, ${tailleTexte(total)} enregistrés`);
  }
  if (n("echec")) morceaux.push(pluriel(n("echec"), "échec à revoir", "échecs à revoir"));
  $("#resume").textContent = morceaux.length ? morceaux.join(" · ") : "Colle un lien ou dépose un fichier pour commencer.";
  $("#vider").hidden = !toutes.some((t) => t.statut === "termine" || t.statut === "annulee");
  $("#annuler-tout").hidden = travail + attente < 2;
  $("#relancer-echecs").hidden = n("echec") < 2;

  const visibles = toutes.filter(FILTRES[S.filtre]);
  const corps = $("#corps-taches");
  const existants = new Map($$("tr[data-id]", corps).map((tr) => [tr.dataset.id, tr]));
  let precedent = null;
  for (const t of visibles) {
    let tr = existants.get(t.id);
    if (!tr) {
      tr = document.createElement("tr");
      tr.dataset.id = t.id;
      tr.innerHTML = '<td class="col-element"></td><td class="format-cell"></td><td class="n duree"></td><td class="n taille"></td><td class="etat"></td><td class="actions-cell"></td>';
    }
    existants.delete(t.id);
    remplirLigne(tr, t);
    const attendu = precedent ? precedent.nextSibling : corps.firstChild;
    if (attendu !== tr) corps.insertBefore(tr, attendu);
    precedent = tr;
  }
  for (const tr of existants.values()) tr.remove();
  const vide = $("#vide");
  vide.hidden = visibles.length > 0;
  vide.textContent = VIDES[S.filtre];
  $("#taches").hidden = visibles.length === 0;
}

function vignette(src, info) {
  if (src) return `<img class="vignette${["image", "pdf"].includes(info?.nature) ? " entiere" : ""}" src="${esc(src)}" alt="" loading="lazy" referrerpolicy="no-referrer">`;
  const nom = !info ? null : info.nature && !["audio", "video"].includes(info.nature) ? info.site : info.video === false ? "SON" : null;
  return `<span class="vignette" aria-hidden="true">${nom ? esc(nom) : '<svg viewBox="0 0 16 16"><path d="M5.5 4v8l6-4z"/></svg>'}</span>`;
}

function longueurSortie(t) {
  if (t.debut == null && t.fin == null) return t.duree;
  const fin = t.fin ?? t.duree;
  return fin == null ? null : Math.max(0, fin - (t.debut || 0));
}

function majCellule(td, html) {
  if (td._html !== html) { td.innerHTML = html; td._html = html; }
}

function resumeOptions(t) {
  const o = t.options || {};
  return [t.sources ? "réunis" : null, o.cote_max ? `${o.cote_max} px max` : null, o.taille_max ? `${o.taille_max} Mo max` : null, o.sans_son ? "sans son" : null,
    o.sous_titres ? "sous-titres" : null, o.volume ? "volume égalisé" : null].filter(Boolean);
}

function remplirLigne(tr, t) {
  const [c1, c2, c3, c4, c5, c6] = tr.children;
  const f = formats()[t.format] || { nom: t.format };
  const origine = t.sources ? `${t.sources.length} fichiers de l'ordinateur` : t.genre === "fichier" ? "Fichier de l'ordinateur" : [t.auteur, t.site].filter(Boolean).join(" · ") || t.source;
  const lg = longueurSortie(t), ta = taille(t.taille);
  const mobile = [`${f.nom}${detailQualite(t.format, t.qualite)}`, duree(lg), tailleTexte(t.taille)].filter(Boolean).join(" · ");
  const sonSeul = t.genre === "fichier" ? { video: false, nature: t.nature, site: t.site } : null;
  const titre = t.fichier ? t.fichier.split(/[\\/]/).pop() : (t.nom || t.titre);
  majCellule(c1, `<div class="cellule-element">${vignette(t.miniature, sonSeul)}
      <div class="element-texte"><span class="element-titre" title="${esc(titre)}">${esc(titre)}</span>
      <span class="element-meta" title="${esc(t.source)}">${esc(origine)}</span>
      <span class="element-meta mobile">${esc(mobile)}</span></div></div>`);
  const details = [];
  if (t.debut != null || t.fin != null) details.push(`extrait ${duree(t.debut || 0)} – ${t.fin != null ? duree(t.fin) : "fin"}`);
  details.push(...resumeOptions(t));
  majCellule(c2, `${esc(f.nom)} <span class="q">${esc(detailQualite(t.format, t.qualite))}</span>${details.length ? `<span class="sub">${esc(details.join(" · "))}</span>` : ""}`);
  majCellule(c3, lg != null ? duree(lg) : tiret);
  majCellule(c4, ta ? `${ta[0]}<span class="unite">${ta[1]}</span>` : tiret);

  let etat;
  if (t.statut === "travail" || t.statut === "attente") {
    const pct = t.statut === "attente" ? 0 : Math.floor(t.progression || 0);
    const texte = t.statut === "attente" ? "En attente d'une place"
      : [t.etape, t.vitesse && !/unknown|N\/A/i.test(t.vitesse) ? t.vitesse.replace("MiB/s", " Mo/s").replace("KiB/s", " Ko/s") : null,
         t.reste && !/unknown|N\/A/i.test(t.reste) ? `${t.reste} restantes` : null].filter(Boolean).join(" · ");
    etat = `<div class="barre" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" aria-label="Progression">
        <div class="barre-fond${t.statut === "attente" ? " attente" : ""}"><div class="barre-plein" style="width:${pct}%"></div></div>
        <span class="pct num">${t.statut === "attente" ? "—" : pct + " %"}</span></div>
      <span class="sub">${esc(texte)}</span>`;
    const plein = c5.querySelector(".barre-plein");
    if (plein && c5._statut === t.statut) {
      plein.style.width = pct + "%";
      c5.querySelector(".pct").textContent = t.statut === "attente" ? "—" : pct + " %";
      c5.querySelector(".barre").setAttribute("aria-valuenow", pct);
      c5.querySelector(".sub").textContent = texte;
      etat = null;
    }
  } else if (t.statut === "termine") {
    etat = `<span class="pill pos">Terminé</span><span class="sub">${heure(t.fini)}</span>`;
  } else if (t.statut === "echec") {
    etat = `<span class="pill neg">Échec</span><span class="sub neg">${esc(t.erreur || "Erreur inconnue.")}</span>`;
  } else {
    etat = `<span class="pill">Annulée</span><span class="sub">${heure(t.fini)}</span>`;
  }
  if (etat !== null) { c5.innerHTML = etat; c5._html = etat; }
  c5._statut = t.statut;

  const b = (action, texte) => `<button class="btn" type="button" data-action="${action}">${texte}</button>`;
  let actions = "";
  if (t.statut === "travail" || t.statut === "attente") actions = b("annuler", "Annuler");
  else if (t.statut === "termine") actions = b("lire", ["image", "document"].includes(f.famille) ? "Ouvrir" : "Lire") + b("afficher", "Afficher");
  else {
    if (/yt-dlp à jour|bloque/i.test(t.erreur || "")) actions = `<button class="btn" type="button" data-maj>Mettre à jour yt-dlp</button>`;
    actions += b("relancer", "Réessayer");
  }
  actions += `<button class="btn ghost icone" type="button" data-action="retirer" aria-label="Retirer de la liste" title="Retirer de la liste (le fichier reste sur le disque)">
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/></svg></button>`;
  majCellule(c6, `<div class="actions">${actions}</div>`);
}

$("#corps-taches").addEventListener("click", async (ev) => {
  if (ev.target.closest("[data-maj]")) { mettreAJour(); return; }
  const bouton = ev.target.closest("[data-action]");
  if (!bouton) return;
  const id = bouton.closest("tr").dataset.id;
  bouton.disabled = true;
  try {
    await api(`/api/taches/${id}/${bouton.dataset.action}`, {});
    rafraichirVite();
  } catch (e) { toast(e.message, true); }
  finally { bouton.disabled = false; }
});

$("#onglets").addEventListener("click", (ev) => {
  const a = ev.target.closest("[data-filtre]");
  if (!a) return;
  ev.preventDefault();
  S.filtre = a.dataset.filtre;
  rendreFile();
});

const actionGroupee = (chemin) => async () => {
  try { await api(chemin, {}); rafraichirVite(); } catch (e) { toast(e.message, true); }
};
$("#vider").addEventListener("click", actionGroupee("/api/vider"));
$("#relancer-echecs").addEventListener("click", actionGroupee("/api/relancer-echecs"));
$("#annuler-tout").addEventListener("click", () => {
  if (confirm("Annuler toutes les conversions en cours et en attente ?")) actionGroupee("/api/annuler-tout")();
});

let minuteurVite;
function rafraichirVite() {
  clearTimeout(minuteurVite);
  minuteurVite = setTimeout(async () => {
    try { const e = await api("/api/etat"); S.etat = e; S.revision = e.revision; rendre(); } catch {}
  }, 60);
}

/* ------------------------------------------------------------------ le compositeur */
const zone = $("#liens");

function ajusterZone() {
  zone.style.height = "auto";
  zone.style.height = Math.min(zone.scrollHeight + 2, 180) + "px";
}

function ajouterSources(lignes) {
  const restes = [];
  for (let l of lignes) {
    l = l.trim().replace(/^"|"$/g, "");
    if (!l) continue;
    if (!estLien(l) && !estChemin(l)) { restes.push(l); continue; }
    if (S.elements.some((e) => e.source === l)) continue;
    const el = { cle: ++compteurCle, source: l, statut: "analyse" };
    S.elements.push(el);
    analyser(el);
  }
  rendreElements();
  return restes;
}

function lireSaisie() {
  const lignes = zone.value.split(/[\r\n\s]+(?=https?:\/\/)|[\r\n]+/);
  if (!zone.value.trim()) return;
  const restes = ajouterSources(lignes);
  zone.value = restes.join("\n");
  ajusterZone();
  if (restes.length) toast("Ce texte n'est pas un lien. Un lien commence par https://", true);
}

async function analyser(el) {
  try {
    el.info = await api("/api/analyser", { source: el.source });
    el.statut = "pret";
  } catch (e) {
    el.statut = "erreur"; el.erreur = e.message;
  }
  rendreElements();
}

zone.addEventListener("input", ajusterZone);
zone.addEventListener("paste", () => setTimeout(lireSaisie, 0));
zone.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); lireSaisie(); }
});
zone.addEventListener("blur", lireSaisie);

$("#coller").addEventListener("click", async () => {
  try {
    const texte = await navigator.clipboard.readText();
    if (!texte.trim()) { toast("Le presse-papiers est vide : copie d'abord un lien.", true); return; }
    zone.value = (zone.value ? zone.value + "\n" : "") + texte;
    lireSaisie();
  } catch {
    zone.focus();
    toast("Le navigateur bloque la lecture du presse-papiers : appuie sur Ctrl+V dans le champ.", true, 4500);
  }
});

// Ctrl+V n'importe où sur la page colle dans le champ des liens
document.addEventListener("keydown", (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "v" && S.vue === "conversions") {
    const cible = ev.target;
    if (cible.matches?.("input, textarea, select, [contenteditable]")) return;
    zone.focus();
  }
});

/* ce qu'on peut faire de chaque élément dépend de sa nature : lien, vidéo, son, image, PDF, document… */
function natureDe(el) {
  if (el.info?.nature) return el.info.nature;
  if (el.info?.video === false) return "audio";
  return estLien(el.source) ? "video" : (S.etat.extensions[extension(el.source)] || "video");
}
function sortiesDe(el) {
  const liste = S.etat.sorties[natureDe(el)] || [];
  if (el.info?.nature === "video" && el.info.audio === false) return liste.filter((f) => famille(f) !== "audio");
  // un PDF ne va vers PDF que pour être réuni avec d'autres fichiers
  if (natureDe(el) === "pdf" && actifs().length < 2) return liste.filter((f) => f !== "pdf");
  return liste;
}
const actifs = () => S.elements.filter((e) => e.statut !== "erreur");
const accepte = (el, f) => sortiesDe(el).includes(f);
/* le format proposé quand le choix général ne convient pas : le dernier choisi pour cette nature, sinon le plus courant */
function formatAuto(el) {
  const n = natureDe(el), sorties = sortiesDe(el), memo = S.etat.reglages.formats?.[n];
  if (sorties.includes(memo)) return memo;
  const defaut = n === "image" && [".jpg", ".jpeg", ".jfif"].includes(extension(el.source)) ? "png" : FORMAT_PAR_NATURE[n];
  return sorties.includes(defaut) ? defaut : sorties[0];
}
/* un élément suit le choix général, sauf s'il a son propre format ou si le choix général ne lui convient pas */
const formatDe = (el) => (el.format && accepte(el, el.format) ? el.format : accepte(el, S.format) ? S.format : formatAuto(el));
const qualiteDe = (el) => (el.format === formatDe(el) ? el.qualite : formatDe(el) === S.format ? S.qualite : qualiteParDefaut(formatDe(el)));
/* si le choix général ne sert à aucun élément, on passe au format qui leur convient */
function ajusterGeneral() {
  const l = actifs();
  if (l.length && !l.some((e) => accepte(e, S.format))) choisirFormat(formatAuto(l[0]), false, false);
}
/* ces éléments partiront ensemble dans un seul PDF */
const versPdf = () => S.elements.filter((e) => e.statut === "pret" && formatDe(e) === "pdf");
function formatsUtilises() {
  const f = new Set(actifs().map(formatDe));
  return f.size ? [...f] : [S.format];
}
function qualiteParDefaut(f) {
  const def = formats()[f], memo = S.etat.reglages.qualites?.[f];
  return def.qualites.some((q) => q[0] === memo) ? memo : def.defaut;
}

function compatible(el) {
  return !el.info || sortiesDe(el).length ? null : "Rien à convertir dans ce fichier.";
}

function extrait() {
  const d = lireTemps($("#debut").value), f = lireTemps($("#fin").value);
  let erreur = null;
  if (Number.isNaN(d) || Number.isNaN(f)) erreur = "Écris les temps comme 1:30 ou 90 (en secondes).";
  else if (d != null && f != null && f <= d) erreur = "La fin doit être après le début.";
  $("#debut").setAttribute("aria-invalid", String(Number.isNaN(d) || (!!erreur && f != null && d != null)));
  $("#fin").setAttribute("aria-invalid", String(Number.isNaN(f) || (!!erreur && f != null && d != null)));
  return { debut: Number.isNaN(d) ? null : d, fin: Number.isNaN(f) ? null : f, erreur };
}

function piste(dureeTotale, ex) {
  if (ex.erreur || (ex.debut == null && ex.fin == null)) return "";
  if (!dureeTotale) return `<span class="element-meta">Extrait ${duree(ex.debut || 0)} – ${ex.fin != null ? duree(ex.fin) : "fin"}</span>`;
  const d0 = Math.min(ex.debut || 0, dureeTotale);
  const d1 = Math.min(ex.fin ?? dureeTotale, dureeTotale);
  if (d0 >= dureeTotale) return `<span class="element-meta neg">Le début dépasse la durée (${duree(dureeTotale)}).</span>`;
  const gauche = (d0 / dureeTotale) * 100, largeur = Math.max(((d1 - d0) / dureeTotale) * 100, 0.6);
  return `<div class="piste" aria-hidden="true"><span class="piste-part" style="left:${gauche}%;width:${largeur}%"></span></div>
    <div class="piste-legende"><span><b>${duree(d0)} – ${duree(d1)}</b> sur ${duree(dureeTotale)}</span><span>${duree(d1 - d0)} gardées</span></div>`;
}

/* chaque élément garde son nœud : le champ du nom ne perd pas le curseur quand la liste se met à jour */
function rendreFormats() {
  const l = actifs();
  $("#types").hidden = l.length > 0;
  for (const b of $$("#types [data-type]")) b.setAttribute("aria-pressed", String(b.dataset.type === S.type));
  const montres = l.length ? new Set(l.flatMap(sortiesDe)) : new Set(TYPES[S.type]);
  for (const g of $$("#formats .groupe-format")) {
    for (const b of $$("[data-format]", g)) b.hidden = !montres.has(b.dataset.format);
    g.hidden = !$$("[data-format]", g).some((b) => !b.hidden);
  }
}

function rendreElements() {
  if (!S.etat) return;
  ajusterGeneral();
  rendreFormats();
  const ex = extrait();
  const liste = $("#elements");
  const existants = new Map($$("li[data-cle]", liste).map((li) => [li.dataset.cle, li]));
  for (const el of S.elements) {
    let li = existants.get(String(el.cle));
    if (!li) {
      li = document.createElement("li");
      li.className = "element";
      li.dataset.cle = el.cle;
      li.innerHTML = `<div class="vig"></div><div class="element-texte"><div class="titre-slot"></div><span class="element-meta meta"></span><div class="suite"></div></div>
        <div class="choix-element" hidden>
          <select class="input" data-choix="format" aria-label="Format de cet élément"></select>
          <select class="input" data-choix="qualite" aria-label="Qualité de cet élément" hidden></select>
        </div>
        <button class="btn ghost retirer" type="button" data-retirer="${el.cle}" aria-label="Retirer">
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/></svg></button>`;
      liste.append(li);
    }
    existants.delete(String(el.cle));
    remplirElement(li, el, ex);
  }
  for (const li of existants.values()) li.remove();

  const erreurEx = $("#erreur-extrait");
  erreurEx.hidden = !ex.erreur;
  erreurEx.textContent = ex.erreur || "";
  rendreQualite();
  rendreOptions();
  $("#general-aide").hidden = S.elements.length < 2;

  const prets = elementsAConvertir();
  const enAnalyse = S.elements.some((e) => e.statut === "analyse" || e.statut === "envoi");
  const bouton = $("#convertir");
  const choisis = [...new Set(prets.map((e) => e.format || S.format))];
  const reunir = $('[data-option="fusion"]').checked && versPdf().length > 1;
  const nom = formats()[choisis[0] || S.format]?.nom || "";
  bouton.disabled = !prets.length || enAnalyse || !!ex.erreur;
  bouton.textContent = enAnalyse ? "Lecture des liens…"
    : reunir && versPdf().length === prets.length ? `Réunir ${prets.length} fichiers en un PDF`
    : choisis.length > 1 ? `Convertir ${pluriel(prets.length, "élément", "éléments")}`
    : prets.length > 1 ? `Convertir ${pluriel(prets.length, "élément", "éléments")} en ${nom}`
    : `Convertir en ${nom}`;
  bouton.title = prets.length ? "" : "Ajoute d'abord un lien ou un fichier";
}

function remplir(slot, html) { if (slot._html !== html) { slot.innerHTML = html; slot._html = html; } }

/* la liste « format » de chaque élément, visible dès qu'il y en a plusieurs */
function remplirChoix(li, el) {
  const bloc = $(".choix-element", li);
  bloc.hidden = el.statut === "erreur" || (S.elements.length < 2 && !el.format);
  if (bloc.hidden) return;
  const [format, qualite] = $$("select", bloc);
  const sorties = sortiesDe(el), suit = accepte(el, S.format);
  remplir(format, `<option value="">${suit ? "Choix général" : "Automatique"} (${esc(formats()[suit ? S.format : formatAuto(el)].nom)})</option>` + GROUPES
    .map(([nom, liste]) => [nom, liste.filter((f) => sorties.includes(f))]).filter(([, liste]) => liste.length).map(([nom, liste]) =>
    `<optgroup label="${nom}">${liste.map((f) => `<option value="${f}">${esc(formats()[f].nom)}</option>`).join("")}</optgroup>`).join(""));
  if (el.format && !sorties.includes(el.format)) { el.format = null; el.qualite = null; }
  format.value = el.format || "";
  bloc.classList.toggle("propre", !!el.format);
  const qualites = el.format ? formats()[el.format].qualites : [];
  qualite.hidden = qualites.length < 2;
  remplir(qualite, qualites.map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join(""));
  if (el.format) qualite.value = el.qualite;
}

function remplirElement(li, el, ex) {
  remplirChoix(li, el);
  const [vig, titreSlot, meta, suite] = [$(".vig", li), $(".titre-slot", li), $(".meta", li), $(".suite", li)];
  let metaTexte = "", suiteHtml = "", vigHtml = vignette(null, { nature: natureDe(el), site: extension(el.source).slice(1).toUpperCase() }), titre = estLien(el.source) ? el.source : el.source.split(/[\\/]/).pop(), modifiable = false;
  meta.classList.remove("neg");
  if (el.statut === "analyse") metaTexte = "Lecture des informations…";
  else if (el.statut === "envoi") metaTexte = `Envoi du fichier… ${Math.floor(el.progression || 0)} %`;
  else if (el.statut === "erreur") { metaTexte = el.erreur; meta.classList.add("neg"); }
  else if (el.info.type === "playlist") {
    const n = el.info.elements.length;
    const total = el.info.elements.reduce((s, e) => s + (e.duree || 0), 0);
    titre = el.info.titre;
    metaTexte = [`Playlist de ${pluriel(n, "vidéo", "vidéos")}`, total ? `${duree(total)} au total` : null, el.info.auteur].filter(Boolean).join(" · ");
    vigHtml = vignette(el.info.elements[0]?.miniature);
    if (!ex.erreur && (ex.debut != null || ex.fin != null)) suiteHtml = `<span class="element-meta">Le même extrait sera pris dans chaque vidéo.</span>`;
  } else {
    const i = el.info;
    titre = i.titre;
    modifiable = true;
    const def = i.nature && !["video", "audio"].includes(i.nature)
      ? [i.site, i.pages ? pluriel(i.pages, "page", "pages") : null, i.largeur ? `${i.largeur} × ${i.hauteur} px` : null, tailleTexte(i.taille)]
      : i.type === "fichier"
      ? [i.site, duree(i.duree), i.hauteur ? `${i.hauteur}p` : (i.video ? null : "son seul"), tailleTexte(i.taille)]
      : [i.auteur, i.site, duree(i.duree), i.hauteur ? `jusqu'à ${i.hauteur}p` : null,
         famille(formatDe(el)) === "video" && $('[data-option="sous_titres"]').checked
           ? (i.sous_titres?.length ? `sous-titres : ${i.sous_titres.slice(0, 4).join(", ")}` : i.sous_titres_auto ? "sous-titres automatiques" : "pas de sous-titres")
           : null];
    metaTexte = def.filter(Boolean).join(" · ");
    vigHtml = vignette(i.miniature, i);
    const souci = compatible(el), plusieurs = famille(formatDe(el)) === "image" && i.pages > 1;
    suiteHtml = souci ? `<span class="element-meta neg">${esc(souci)}</span>`
      : plusieurs ? `<span class="element-meta">Une image par page, rangées dans un dossier.</span>` : piste(i.duree, ex);
  }
  remplir(vig, vigHtml);
  meta.textContent = metaTexte;
  remplir(suite, suiteHtml);
  // le titre : un champ modifiable pour renommer le fichier, sinon du texte
  const champ = $("input", titreSlot);
  if (modifiable) {
    if (!champ) {
      titreSlot.innerHTML = `<input class="titre-edit" type="text" spellcheck="false" aria-label="Nom du fichier" title="Clique pour renommer le fichier">`;
      const input = $("input", titreSlot);
      input.value = el.nom ?? titre;
      input.addEventListener("input", () => { el.nom = input.value; });
      titreSlot._html = null;
    } else if (document.activeElement !== champ && el.nom == null) {
      champ.value = titre;
    }
  } else {
    remplir(titreSlot, `<span class="element-titre" title="${esc(titre)}">${esc(titre)}</span>`);
  }
}

function elementsAConvertir() {
  const res = [];
  for (const el of S.elements) {
    if (el.statut !== "pret" || compatible(el)) continue;
    const f = formatDe(el);
    const choix = f === S.format && !el.format ? {} : { format: f, qualite: qualiteDe(el) };
    if (el.info.type === "playlist") res.push(...el.info.elements.filter((e) => e.source).map((e) => ({ ...e, ...choix })));
    else {
      const nom = el.nom != null && el.nom.trim() && el.nom.trim() !== el.info.titre ? el.nom.trim() : null;
      res.push({ ...el.info, nom, ...choix });
    }
  }
  return res;
}

$("#elements").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-retirer]");
  if (!b) return;
  S.elements = S.elements.filter((e) => String(e.cle) !== b.dataset.retirer);
  rendreElements();
});

$("#elements").addEventListener("change", (ev) => {
  const quoi = ev.target.dataset.choix;
  if (!quoi) return;
  const el = S.elements.find((e) => String(e.cle) === ev.target.closest("li").dataset.cle);
  if (!el) return;
  if (quoi === "format") {
    el.format = ev.target.value || null;
    el.qualite = el.format ? qualiteParDefaut(el.format) : null;
  } else el.qualite = ev.target.value;
  rendreElements();
});

/* qualité : une seule valeur s'affiche en texte ; les qualités au-dessus de la source sont signalées */
function rendreQualite() {
  const def = formats()[S.format];
  if (!def) return;
  const select = $("#qualite"), fixe = $("#qualite-fixe");
  const unique = def.qualites.length < 2;
  select.hidden = unique;
  fixe.hidden = !unique;
  fixe.textContent = unique ? def.qualites[0][1] : "";
  fixe.title = unique ? "Ce format garde toujours la meilleure qualité possible" : "";
  $("#label-qualite").htmlFor = unique ? "" : "qualite";
  let max = null;
  if (def.famille === "video") {
    const hauteurs = S.elements.filter((e) => e.statut === "pret" && formatDe(e) === S.format && !e.format && e.info?.hauteur).map((e) => e.info.hauteur);
    if (hauteurs.length) max = Math.max(...hauteurs);
  }
  const html = def.qualites.map(([v, l]) => `<option value="${v}"${v === S.qualite ? " selected" : ""}>${esc(l)}</option>`).join("");
  if (select._html !== html) { select.innerHTML = html; select._html = html; }
  const aide = $("#qualite-aide");
  const auDela = max && S.qualite !== "max" && Number(S.qualite) > max;
  aide.hidden = !auDela;
  aide.textContent = auDela ? `La source est en ${max}p : le fichier restera en ${max}p.` : "";
}

function rendreOptions() {
  const utilises = formatsUtilises(), familles = utilises.map((f) => famille(f));
  for (const el of $$("#composer [data-pour]")) {
    const pour = el.dataset.pour.split(" ");
    el.hidden = !pour.some((p) => familles.includes(p) || utilises.includes(p) || (p === "fusion" && versPdf().length > 1));
  }
  const sansSon = $('[data-option="sans_son"]').checked;
  const volume = $('[data-option="volume"]');
  volume.disabled = sansSon && !familles.includes("audio");
  volume.closest(".option").classList.toggle("inactif", volume.disabled);
  $("#options-plus").hidden = !$$("#options-plus [data-pour]").some((e) => !e.hidden);
}

function optionsChoisies() {
  const o = {};
  for (const el of $$("[data-option]")) {
    if (el.closest("[data-pour]").hidden || el.disabled) continue;
    o[el.dataset.option] = el.type === "checkbox" ? el.checked : (el.value ? Number(el.value) : null);
  }
  return o;
}

$("#composer").addEventListener("change", (ev) => {
  if (!ev.target.matches("[data-option]")) return;
  const o = {};
  for (const el of $$("[data-option]")) o[el.dataset.option] = el.type === "checkbox" ? el.checked : (el.value ? Number(el.value) : null);
  sauverReglages({ options: o });
  rendreElements();
});

function choisirFormat(f, sauver = true, rendu = true) {
  S.format = f;
  for (const b of $$("[data-format]")) b.setAttribute("aria-pressed", String(b.dataset.format === f));
  const def = formats()[f];
  S.qualite = qualiteParDefaut(f);
  $("#qualite")._html = null;
  $("#format-aide").textContent = def.aide;
  if (rendu) rendreElements();
  if (sauver) {
    // retenu pour les prochains fichiers du même genre
    const l = actifs(), sorties = S.etat.sorties;
    const natures = l.length ? [...new Set(l.filter((e) => accepte(e, f)).map(natureDe))]
      : { media: ["video", "audio"], image: ["image"], document: ["pdf", "texte", "tableur", "presentation"] }[S.type].filter((n) => sorties[n].includes(f));
    sauverReglages({ format: f, formats: { ...(S.etat.reglages.formats || {}), ...Object.fromEntries(natures.map((n) => [n, f])) } });
  }
}

$("#types").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-type]");
  if (!b) return;
  S.type = b.dataset.type;
  const memo = S.etat.reglages.formats || {};
  const f = { media: memo.video || "mp4", image: memo.image || "jpg", document: memo.texte || "pdf" }[S.type];
  choisirFormat(TYPES[S.type].includes(f) ? f : TYPES[S.type][0], false);
});

$("#formats").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-format]");
  if (b) choisirFormat(b.dataset.format);
});
$("#qualite").addEventListener("change", (ev) => {
  S.qualite = ev.target.value;
  rendreQualite();
  sauverReglages({ qualites: { ...(S.etat.reglages.qualites || {}), [S.format]: S.qualite } });
});
for (const id of ["#debut", "#fin"]) $(id).addEventListener("input", rendreElements);

$("#composer").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  lireSaisie();
  const elements = elementsAConvertir();
  const ex = extrait();
  if (!elements.length || ex.erreur) return;
  const bouton = $("#convertir");
  bouton.disabled = true;
  if (preference("notif", true) && "Notification" in window && Notification.permission === "default") {
    Notification.requestPermission().catch(() => {});
  }
  try {
    const r = await api("/api/ajouter", { elements, format: S.format, qualite: S.qualite, debut: ex.debut, fin: ex.fin, options: optionsChoisies() });
    S.type = typeDe(S.format);
    S.elements = S.elements.filter((e) => e.statut !== "pret" || compatible(e));
    $("#debut").value = ""; $("#fin").value = "";
    toast(`${pluriel(r.ids.length, "conversion ajoutée", "conversions ajoutées")} à la file.`);
    if (S.filtre === "termine" || S.filtre === "echec") S.filtre = "toutes";
    rendreElements();
    rafraichirVite();
  } catch (e) { toast(e.message, true); bouton.disabled = false; }
});

$("#choisir-fichiers").addEventListener("click", async (ev) => {
  const b = ev.currentTarget;
  b.disabled = true;
  b.textContent = "Fenêtre de choix ouverte…";
  toast("Une fenêtre Windows s'est ouverte pour choisir tes fichiers. Si tu ne la vois pas, regarde dans la barre des tâches.", false, 5000);
  try {
    const r = await api("/api/choisir-fichiers", {});
    for (const info of r.elements) {
      if (S.elements.some((e) => e.source === info.source)) continue;
      S.elements.push({ cle: ++compteurCle, source: info.source, statut: "pret", info });
    }
    for (const x of r.erreurs || []) S.elements.push({ cle: ++compteurCle, source: x.source, statut: "erreur", erreur: x.erreur });
    if (r.elements.length) { $("#toast").hidden = true; toast(`${pluriel(r.elements.length, "fichier ajouté", "fichiers ajoutés")}.`); }
    else $("#toast").hidden = true;
    rendreElements();
  } catch (e) { toast(e.message, true); }
  finally { b.disabled = false; b.textContent = "Choisir des fichiers…"; }
});

/* glisser-déposer : les fichiers sont copiés vers le convertisseur, puis convertis */
const composer = $("#composer");
let profondeur = 0;
const avecFichiers = (ev) => [...(ev.dataTransfer?.types || [])].includes("Files");
document.addEventListener("dragenter", (ev) => { if (avecFichiers(ev)) { profondeur++; composer.classList.add("survol"); } });
document.addEventListener("dragleave", (ev) => { if (avecFichiers(ev) && --profondeur <= 0) { profondeur = 0; composer.classList.remove("survol"); } });
document.addEventListener("dragover", (ev) => { if (avecFichiers(ev)) ev.preventDefault(); });
document.addEventListener("drop", (ev) => {
  if (!avecFichiers(ev)) return;
  ev.preventDefault();
  profondeur = 0;
  composer.classList.remove("survol");
  if (S.vue !== "conversions") location.hash = "#conversions";
  for (const f of ev.dataTransfer.files) televerser(f);
});

function televerser(fichier) {
  const el = { cle: ++compteurCle, source: fichier.name, statut: "envoi", progression: 0 };
  S.elements.push(el);
  rendreElements();
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/televerser");
  xhr.setRequestHeader("X-Nom", encodeURIComponent(fichier.name));
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable) return;
    el.progression = (e.loaded / e.total) * 100;
    rendreElements();
  };
  xhr.onload = () => {
    let d = {};
    try { d = JSON.parse(xhr.responseText); } catch {}
    if (xhr.status === 200) { el.statut = "pret"; el.info = d; el.source = d.source; }
    else { el.statut = "erreur"; el.erreur = d.erreur || "L'envoi a échoué."; }
    rendreElements();
  };
  xhr.onerror = () => { el.statut = "erreur"; el.erreur = "L'envoi a échoué."; rendreElements(); };
  xhr.send(fichier);
}

/* ------------------------------------------------------------------ destination, raccourcis et réglages */
async function changerDossier() {
  toast("Une fenêtre Windows s'est ouverte pour choisir le dossier.", false, 4000);
  try {
    const r = await api("/api/choisir-dossier", {});
    if (r.change) { toast("Les prochaines conversions iront dans ce dossier."); rafraichirVite(); }
    else $("#toast").hidden = true;
  } catch (e) { toast(e.message, true); }
}
const ouvrirDossier = () => api("/api/ouvrir-dossier", {}).catch((e) => toast(e.message, true));
$("#dest-changer").addEventListener("click", changerDossier);
$("#reglage-changer").addEventListener("click", changerDossier);
$("#dest-ouvrir").addEventListener("click", ouvrirDossier);
$("#reglage-ouvrir").addEventListener("click", ouvrirDossier);

document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-raccourci]");
  if (!b) return;
  const ou = b.dataset.raccourci === "les-deux" ? ["bureau", "demarrer"] : [b.dataset.raccourci];
  b.disabled = true;
  try {
    for (const o of ou) await api("/api/raccourci", { ou: o });
    toast(ou.length > 1 ? "Raccourcis créés sur le Bureau et dans le menu Démarrer." : `Raccourci créé ${ou[0] === "bureau" ? "sur le Bureau" : "dans le menu Démarrer"}.`);
    rafraichirVite();
  } catch (e) { toast(e.message, true); }
  finally { b.disabled = false; }
});
$("#masquer-bandeau").addEventListener("click", () => sauverReglages({ raccourci_masque: true }));

async function mettreAJour() {
  try { await api("/api/mettre-a-jour", {}); toast("Mise à jour de yt-dlp lancée…"); rafraichirVite(); }
  catch (e) { toast(e.message, true); }
}
$("#mettre-a-jour").addEventListener("click", mettreAJour);

let minuteurEnregistre;
async function sauverReglages(changes, montrer = false) {
  try {
    S.etat.reglages = await api("/api/reglages", changes);
    if (montrer) {
      const s = $("#enregistre");
      s.hidden = false;
      clearTimeout(minuteurEnregistre);
      minuteurEnregistre = setTimeout(() => (s.hidden = true), 1800);
    }
    rendreReglages();
    rendreShell();
  } catch (e) { toast(e.message, true); }
}

function rendreReglages() {
  const r = S.etat.reglages;
  $("#reglage-dossier").textContent = r.dossier;
  for (const i of $$('#reglage-nom input')) i.checked = i.value === r.nom;
  for (const b of $$("#reglage-simultanees button")) b.setAttribute("aria-pressed", String(Number(b.value) === r.simultanees));
  $("#reglage-ouvrir-fin").checked = !!r.ouvrir_a_la_fin;
  const rac = S.etat.raccourcis || {};
  for (const ou of ["bureau", "demarrer"]) {
    $(`#raccourci-${ou}`).textContent = !(ou in rac) ? "Vérification…" : rac[ou] ? "Créé" : "Pas encore";
    $(`#raccourci-${ou}`).classList.toggle("ok", !!rac[ou]);
    $(`[data-raccourci="${ou}"]`).textContent = rac[ou] ? "Recréer" : "Créer";
  }
  const o = S.etat.outils;
  const module = "relance « Lancer le convertisseur.bat »";
  const installer = { LibreOffice: "winget install TheDocumentFoundation.LibreOffice", Pillow: module, pypdf: module, "yt-dlp": "winget install yt-dlp.yt-dlp", ffmpeg: "winget install Gyan.FFmpeg", ffprobe: "winget install Gyan.FFmpeg" };
  const html = !o ? '<tr><td colspan="2">Vérification des outils…</td></tr>' : ["yt-dlp", "ffmpeg", "LibreOffice", "Pillow", "pypdf"].map((n) => `<tr><td>${n}</td><td>${o[n]?.chemin
    ? `${esc(o[n].version || "version inconnue")}<span class="chemin">${esc(o[n].chemin)}</span>`
    : `<span class="manque">Introuvable.</span><span class="chemin">Installe-le avec : ${installer[n]}</span>`}</td></tr>`).join("");
  if ($("#outils")._html !== html) { $("#outils").innerHTML = html; $("#outils")._html = html; }
  const maj = S.etat.maj;
  $("#mettre-a-jour").disabled = maj?.etat === "en cours";
  $("#mettre-a-jour").textContent = maj?.etat === "en cours" ? "Mise à jour en cours…" : "Mettre à jour yt-dlp";
  $("#etat-maj").textContent = maj?.message || "";
  $("#etat-maj").className = "stamp-maj" + (maj?.etat === "echec" ? " neg" : "");
}

$("#reglage-nom").addEventListener("change", (ev) => sauverReglages({ nom: ev.target.value }, true));
$("#reglage-simultanees").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (b) sauverReglages({ simultanees: Number(b.value) }, true);
});
$("#reglage-ouvrir-fin").addEventListener("change", (ev) => sauverReglages({ ouvrir_a_la_fin: ev.target.checked }, true));
$("#reglage-notif").addEventListener("change", async (ev) => {
  retenir("notif", ev.target.checked);
  if (ev.target.checked && "Notification" in window && Notification.permission !== "granted") {
    const p = await Notification.requestPermission().catch(() => "denied");
    if (p !== "granted") toast("Le navigateur a refusé les notifications : autorise-les dans les réglages du site.", true, 5000);
  }
  const s = $("#enregistre"); s.hidden = false; setTimeout(() => (s.hidden = true), 1800);
});

/* ------------------------------------------------------------------ pour tes projets */
function rendreProjets() {
  const racine = S.etat.racine;
  $("#code-cli").textContent =
`cd "${racine}"

python convertir.py "https://www.youtube.com/watch?v=…" -f mp3
python convertir.py "C:\\Vidéos\\clip.mov" -f mp4 -q 720
python convertir.py "https://youtu.be/…" -f mp4 --debut 1:30 --fin 2:10
python convertir.py "https://youtu.be/…" -f mp4 --taille-max 10
python convertir.py photo.heic -f jpg --cote-max 1920
python convertir.py rapport.docx -f pdf
python convertir.py page1.jpg page2.jpg -f pdf --reunir`;
  $("#code-py").textContent =
`import sys
sys.path.insert(0, r"${racine}")
from moteur import convertir

chemin = convertir(
    "https://www.youtube.com/watch?v=…",
    format="mp3", qualite="320",
    dossier=r"D:\\Projet\\sons",     # facultatif
    debut="0:30", fin="1:15",       # facultatif
    volume=True,                    # volume égalisé
)
print(chemin)`;
  $("#code-claude").textContent =
`Utilise le convertisseur qui est dans
${racine}
pour transformer ce lien en MP3 : https://…`;
  $("#table-formats").innerHTML = Object.entries(formats()).map(([cle, f]) => `<tr>
      <td>${esc(f.nom)}</td><td>${{ video: "Vidéo", audio: "Audio", animation: "Animation", image: "Image", document: "Document" }[f.famille]}</td>
      <td class="q">${esc(f.qualites.map((q) => q[1]).join(", "))}</td><td>${esc(f.aide)}</td></tr>`).join("");
}

document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-copier]");
  if (!b) return;
  const texte = document.getElementById(b.dataset.copier).textContent;
  try { await navigator.clipboard.writeText(texte); } catch {
    const t = document.createElement("textarea"); t.value = texte; document.body.append(t); t.select(); document.execCommand("copy"); t.remove();
  }
  const avant = b.textContent;
  b.textContent = "Copié";
  setTimeout(() => (b.textContent = avant), 1400);
});

/* ------------------------------------------------------------------ navigation */
const TITRES = { conversions: "Conversions", reglages: "Réglages", projets: "Pour tes projets" };
function router() {
  if (!S.connecte) return;
  const vue = (location.hash.slice(1) || "conversions");
  S.vue = TITRES[vue] ? vue : "conversions";
  $("#hors-service").hidden = true;
  for (const v of $$("[data-vue]")) v.hidden = v.dataset.vue !== S.vue;
  for (const a of $$("[data-nav]")) {
    if (a.dataset.nav === S.vue) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  if (S.etat) rendreShell();
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", router);

$("#quitter").addEventListener("click", async () => {
  const enCours = (S.etat?.taches || []).filter((t) => t.statut === "travail" || t.statut === "attente").length;
  if (enCours && !confirm(`${pluriel(enCours, "conversion sera interrompue", "conversions seront interrompues")}. Fermer quand même ?`)) return;
  S.ferme = true;
  try { await api("/api/quitter", {}); } catch {}
  toast("Le convertisseur est fermé. Rouvre-le avec son raccourci ou « Lancer le convertisseur.bat ».", false, 0);
});

// fermer l'onglet arrête le convertisseur dès que plus rien ne tourne
window.addEventListener("pagehide", () => { if (!S.ferme && S.connecte) navigator.sendBeacon("/api/au-revoir"); });

/* ------------------------------------------------------------------ démarrage */
for (const v of $$("[data-vue]")) v.hidden = true;
if (location.protocol === "file:") {
  horsService("Tu as ouvert la page directement, comme un simple fichier. Elle doit être ouverte par le convertisseur, sinon les formats et les qualités restent vides.");
} else {
  rafraichir();
}
