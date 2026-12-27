"""Configuration d'une cuisson ciblée (dictionnaire JSON) et résolution des racines."""
import json
import os
import re

from . import enligne, lua, repris, toml_assets
from .chemins import norm, paquet_propre

DEFAUT = {
    "uproject": "",
    "moteur": "",                 # racine du moteur ; vide = d'après EngineAssociation
    "maps": [],                   # paquets : /Game/Maps/MaCarte
    "liste_blanche": {"paquets": [], "dossiers": [], "fichier": ""},
    "lua": "",                    # dossier Packages/ d'un serveur nanos (relevé pack::Asset)
    "packs_assets": [],           # dossiers « Assets » de serveurs (résolution des clés par les Assets.toml)
    "avant_packs": [],            # packs comptés dans « avant » au rapport (en plus de ancien_pack)
    "ancien_pack": "",            # dossier d'un pack CUIT existant (en-tête, clés, tailles « avant », garde-fou des shaders)
    "assets_toml_reference": "",  # Assets.toml (ou dossier qui le contient) servant de source de clés SANS pack cuit
    "superposer": False,          # mode superposition / delta : le nouveau pack se pose par-dessus le pack en ligne (opt-in)
    "en_ligne": "",               # superposition : manifeste md5 (sortie de md5sum) ou dossier du pack en ligne ; vide = ancien_pack cuit
    "en_ligne_copies": [],        # superposition : dossiers locaux pouvant contenir la version en ligne d'un fichier (mesure du bruit)
    "sortie": "",                 # dossier où écrire le NOUVEAU pack (jamais l'ancien)
    "travail": "",                # dossier des cuissons intermédiaires (SSD de préférence)
    "nom_pack": "",
    "dossiers_pack": [],          # unreal_folders du pack ; vide = repris de l'ancien pack
    "plugin": None,               # is_plugin_content ; None = repris de l'ancien pack
    "moteur_inclus": [],          # plugins du moteur à embarquer (Water, Landmass...)
    "version_pack": "",
    "titre_pack": "",
    "auteur_pack": "",
    "prerequis": None,            # assets_requirements ; None = repris de l'ancien pack
    "lot_max_caracteres": 11000,  # longueur cumulée des -PACKAGE d'un lot (limite ~16 000 de la ligne de commande)
    "sans_ddc_materiaux": False,  # -nomaterialtranslationddc (après un renommage de masse)
    "threads_shaders_inutilises": 3,   # défaut du moteur ; 0 = ne pas toucher au réglage (12 ralentissait : mesuré par OP1)
    "copie_legere": "",           # dossier d'une copie légère du projet (jonctions) où cuire ; vide = cuire dans le projet
    "dossiers_plugins_en_plus": [],
    "cuits_repris": [],           # fichiers déjà cuits sans source, repris tels quels : [{"dossier", "montage", "inclure"}] (repris.py)
}


def charger(chemin=None, surcharges=None):
    cfg = json.loads(json.dumps(DEFAUT))
    if chemin:
        try:
            with open(chemin, "r", encoding="utf-8-sig") as f:
                lu = json.load(f)
        except OSError:
            raise SystemExit("config introuvable ou illisible : " + chemin)
        except ValueError as e:
            raise SystemExit("config illisible (JSON invalide) : %s : %s" % (chemin, e))
        inconnues = sorted(k for k in lu if k not in DEFAUT and not k.startswith("_"))
        if inconnues:
            cfg.setdefault("_notes", []).append("config : réglage(s) inconnu(s), ignoré(s) (faute de frappe ?) : " + ", ".join(inconnues))
        cfg.update(lu)
    for k, v in (surcharges or {}).items():
        if v is not None and v != [] and v != "":
            cfg[k] = v
    for k, d in DEFAUT.items():                     # "maps": "/Game/X" au lieu de ["/Game/X"] : sinon lu lettre par lettre
        if isinstance(d, list) and isinstance(cfg[k], str):
            cfg[k] = [cfg[k]] if cfg[k] else []
    cfg["liste_blanche"] = {**json.loads(json.dumps(DEFAUT["liste_blanche"])), **(cfg["liste_blanche"] or {})}
    for k in ("paquets", "dossiers"):
        if isinstance(cfg["liste_blanche"][k], str):
            cfg["liste_blanche"][k] = [cfg["liste_blanche"][k]]
    return cfg


def _a_des_fichiers_cuits(d):
    for _r, _s, fs in os.walk(d):
        if any(f.endswith((".uexp", ".uasset", ".umap")) for f in fs):
            return True
    return False


def chemin_toml_reference(cfg):
    """Assets.toml servant de source de clés : assets_toml_reference (fichier ou dossier) sinon <ancien_pack>/Assets.toml, sinon ''."""
    r = cfg.get("assets_toml_reference") or ""
    if r:
        t = os.path.join(r, "Assets.toml") if os.path.isdir(r) else r
        if not os.path.isfile(t):
            raise SystemExit("assets_toml_reference introuvable : " + r)
        return norm(os.path.abspath(t))
    if cfg.get("ancien_pack"):
        t = os.path.join(cfg["ancien_pack"], "Assets.toml")
        if not os.path.isfile(t):
            raise SystemExit("ancien pack sans Assets.toml : " + cfg["ancien_pack"])
        return norm(os.path.abspath(t))
    return ""


def completer(cfg):
    """Dérive dossiers_pack/plugin/prerequis de la référence (Assets.toml de référence ou de l'ancien pack), normalise les chemins.
    Modifie et renvoie cfg. Clés internes : _toml_reference, _ancien_pack_cuit, _notes."""
    cfg.setdefault("_notes", [])
    cfg["maps"] = list(dict.fromkeys(p for p in (paquet_propre(m) for m in cfg.get("maps") or []) if p))
    cfg["_toml_reference"] = chemin_toml_reference(cfg)
    cfg["_ancien_pack_cuit"] = bool(cfg.get("ancien_pack")) and _a_des_fichiers_cuits(cfg["ancien_pack"])
    if cfg.get("ancien_pack") and not cfg["_ancien_pack_cuit"]:
        n = ("NOTE : l'ancien pack %s ne contient que son Assets.toml (aucun fichier cuit) : il sert de RÉFÉRENCE DE CLÉS "
             "(comme assets_toml_reference) ; garde-fou des shaders en repli (au moins un .uexp avec DXBC/DXIL), comparaison à l'ancien pack impossible"
             % cfg["ancien_pack"])
        if n not in cfg["_notes"]:
            cfg["_notes"].append(n)
    if cfg["_toml_reference"]:
        a = toml_assets.lire(cfg["_toml_reference"])
        if not cfg["dossiers_pack"]:
            cfg["dossiers_pack"] = a["unreal_folders"]
        if cfg["plugin"] is None:
            cfg["plugin"] = a["plugin"]
        if cfg["prerequis"] is None:
            cfg["prerequis"] = a["requirements"]
        for k, v in (("version_pack", a["version"]), ("titre_pack", a["title"]), ("auteur_pack", a["author"])):
            if not cfg[k]:
                cfg[k] = v
        cfg["_version_unreal_ancien"] = a["version_unreal"]
        if not cfg["nom_pack"]:
            base = cfg["ancien_pack"] or os.path.dirname(cfg["_toml_reference"])
            cfg["nom_pack"] = os.path.basename(norm(base).rstrip("/"))
    if cfg.get("superposer"):
        if not cfg.get("en_ligne"):
            if cfg["_ancien_pack_cuit"]:
                cfg["en_ligne"] = cfg["ancien_pack"]
            else:
                raise SystemExit("superposer : donner en_ligne (manifeste md5 du pack en ligne, ou dossier du pack cuit en ligne)")
        if not os.path.exists(cfg["en_ligne"]):
            raise SystemExit("en_ligne introuvable : " + cfg["en_ligne"])
        if not cfg["_toml_reference"]:
            raise SystemExit("superposer : il faut l'Assets.toml en ligne (assets_toml_reference ou ancien_pack)")
    if cfg["plugin"] is None:
        cfg["plugin"] = False
    if cfg["prerequis"] is None:
        cfg["prerequis"] = []
    for k in ("dossiers_pack", "moteur_inclus"):       # « Dos/ » ou « /Game/Dos » : cuits, mais reconnus nulle part ensuite
        cfg[k] = list(dict.fromkeys(d for d in (re.sub(r"(?i)^game/", "", norm(str(x)).strip("/ ")) for x in cfg[k] or []) if d))
    if not cfg["dossiers_pack"]:
        raise SystemExit("dossiers_pack vide : donner --dossiers (ex. MonDossier), --assets-toml-reference ou --ancien-pack")
    if not cfg["nom_pack"]:
        raise SystemExit("nom_pack vide : donner --nom-pack")
    if not cfg["uproject"]:
        raise SystemExit("uproject manquant")
    repris.normaliser(cfg)
    cfg["uproject"] = norm(os.path.abspath(cfg["uproject"]))
    return cfg


def inventaire(cfg):
    """Assets.toml connus pour résoudre les clés : packs_assets + la référence (qui l'emporte pour nom_pack).
    nom_pack est toujours connu (éventuellement sans entrée) : ses clés inconnues peuvent devenir des clés neuves."""
    packs = toml_assets.inventaire_packs(cfg["packs_assets"]) if cfg.get("packs_assets") else {}
    if cfg.get("_toml_reference"):
        r = toml_assets.lire(cfg["_toml_reference"])
        packs[cfg["nom_pack"]] = toml_assets.info_pack(r, os.path.dirname(cfg["_toml_reference"]))
    if cfg.get("nom_pack") and cfg["nom_pack"] not in packs:
        packs[cfg["nom_pack"]] = {"dossier": "", "plugin": bool(cfg.get("plugin")), "unreal_folders": list(cfg.get("dossiers_pack") or []),
                                  "requirements": list(cfg.get("prerequis") or []), "entrees": {}, "homonymes": {}}
    return packs


def incoherences(cfg, mnt):
    """Réglages qui donneraient un pack vide ou cassé, repérables avant de lancer Unreal. -> (alertes, dossiers du pack absents du projet)"""
    alertes, absents, autre_genre = [], [], []
    for f in cfg["dossiers_pack"]:
        m = mnt.montage(f)
        en_plugin = bool(m) and m["genre"].startswith("plugin") and os.path.isdir(m["content"])
        en_content = os.path.isdir(mnt.racine + "/Content/" + f)
        if not (en_plugin if cfg["plugin"] else en_content):
            absents.append(f)
            if en_content if cfg["plugin"] else en_plugin:
                autre_genre.append(f)
    if autre_genre:
        alertes.append("DOSSIERS DU PACK : %s : %s ; %s" % (", ".join(autre_genre), *(
            ("dans le Content du projet, pas dans un plugin", "décocher « Le contenu est un plugin » (plugin : false)") if cfg["plugin"] else
            ("dans un plugin, pas dans le Content du projet", "cocher « Le contenu est un plugin » (plugin : true)"))))
    reste = [f for f in absents if f not in autre_genre]
    if reste and not cfg.get("superposer"):
        alertes.append("DOSSIERS DU PACK absents du projet, rien n'en sera cuit : " + ", ".join(reste))
    if cfg["moteur_inclus"] and not cfg["plugin"]:
        alertes.append("PLUGINS DU MOTEUR DANS UN PACK DE CONTENU : nanos veut un pack fait SOIT de dossiers de Content, SOIT de plugins, jamais les deux "
                       "(un seul is_plugin_content par pack) : %s ne sera pas trouvé en jeu. Le mettre dans un pack à part (plugin : true) et ajouter ce pack "
                       "aux prérequis" % ", ".join(cfg["moteur_inclus"]))
    return alertes, absents


def fichier_du_chemin(cfg, chemin):
    """Chemin d'Assets.toml -> chemin dans le pack, sans extension : plugin -> Plug/Content/sous/Asset ; /Game -> Dossier/sous/Asset."""
    parts = chemin.split("/")
    return (parts[0] + "/Content/" + "/".join(parts[1:])) if cfg["plugin"] else chemin


def prefixes_pack(cfg):
    """Préfixes de paquets appartenant au pack, en minuscules : plugin -> /Dossier ; sinon /Game/Dossier."""
    return [("/" + f if cfg["plugin"] else "/Game/" + f).lower() for f in cfg["dossiers_pack"]]


def dans_pack(cfg, paquet):
    p = paquet.lower()
    return any(p == x or p.startswith(x + "/") for x in prefixes_pack(cfg))


def racines_supplementaires(cfg, mnt, packs):
    """Liste blanche + Lua -> {'paquets': {paquet: raison}, 'lua': {...}, 'alertes': [...]}"""
    rac, alertes = {}, []
    lb = cfg["liste_blanche"]
    entrees = list(lb.get("paquets", [])) + list(lb.get("dossiers", []))
    f = lb.get("fichier")
    if f:
        try:
            with open(f, "r", encoding="utf-8-sig") as h:
                lignes = h.read().splitlines()
        except OSError:
            raise SystemExit("liste blanche introuvable : " + f)
        entrees += [x for x in (ligne.split("#")[0].strip() for ligne in lignes) if x]
    for e in entrees:
        e = paquet_propre(e)
        if not e:
            continue
        if mnt.fichier_source(e):
            rac[e] = "liste blanche (asset)"
            continue
        # les acteurs externes d'une carte World Partition ne se cuisent pas seuls : c'est la carte qui les embarque
        lot = [q for q in mnt.paquets_du_dossier(e) if "/__External" not in q]
        if lot:
            for q in lot:
                rac[q] = "liste blanche (dossier %s)" % e
        else:
            alertes.append("liste blanche : « %s » n'existe pas (ni asset ni dossier)" % e)
    lb_paquets = sorted(rac)
    res_lua = None
    if cfg["lua"]:
        rel = lua.scanner(cfg["lua"])
        res_lua = lua.resoudre(rel, packs)
        res_lua["concat"] = rel["concat"]
        res_lua["enveloppes"] = rel["enveloppes"]
        res_lua["fichiers"] = rel["fichiers"]
        res_lua["clefs_trouvees"] = len(rel["cles"])
        res_lua["clefs_concat_resolues"] = len(rel["cles_concat"])
        autres = {}
        en_ligne = enligne.EnLigne(cfg["en_ligne"], cfg["nom_pack"]) if cfg.get("superposer") else None
        res_lua["sans_source_en_ligne"], res_lua["sans_source"], res_lua["cartes_non_ajoutees"] = [], [], []
        for r in res_lua["resolues"]:
            if dans_pack(cfg, r["paquet"]):
                source = mnt.fichier_source(r["paquet"])
                fiche = {"cle": "%s::%s" % (r["pack"], r["cle"]), "paquet": r["paquet"], "sources": r["sources"][:2]}
                if source and source.lower().endswith(".umap") and r["paquet"] not in rac and r["paquet"].lower() not in {m.lower() for m in cfg["maps"]}:
                    res_lua["cartes_non_ajoutees"].append(fiche)      # même règle que pour une clé neuve : une carte n'entre que par « maps »
                elif source:
                    rac.setdefault(r["paquet"], "Lua %s::%s" % (r["pack"], r["cle"]))
                else:
                    k = fichier_du_chemin(cfg, r["chemin"])
                    deja = en_ligne is not None and (en_ligne.a(k + ".uasset") or en_ligne.a(k + ".umap"))
                    res_lua["sans_source_en_ligne" if deja else "sans_source"].append(fiche)
            else:
                autres[r["pack"]] = autres.get(r["pack"], 0) + 1
        res_lua["vers_autres_packs"] = autres
        for c in res_lua["cartes_non_ajoutees"]:
            alertes.append("Lua cite la carte %s (%s) : NON ajoutée (une carte n'entre que par « maps », elle tire toutes ses dépendances)%s"
                           % (c["cle"], c["paquet"], " ; sa version en ligne reste en place" if en_ligne else " ; l'ajouter aux cartes si elle doit être dans ce pack"))
        if res_lua["sans_source"]:
            alertes.append("Lua cite %d clé(s) dont le fichier source est absent du projet%s : %s%s" % (
                len(res_lua["sans_source"]), " ET du pack en ligne" if en_ligne else "",
                ", ".join("%s -> %s" % (c["cle"], c["paquet"]) for c in res_lua["sans_source"][:8]),
                " … (liste complète au rapport)" if len(res_lua["sans_source"]) > 8 else ""))
        if res_lua["sans_source_en_ligne"]:
            alertes.append("NOTE : %d clé(s) citées par le Lua n'ont pas de source dans ce projet mais leur fichier est en ligne : gardées telles quelles (superposition)"
                           % len(res_lua["sans_source_en_ligne"]))
        for p in res_lua["prefixes"]:
            if p["pack"] == cfg["nom_pack"]:
                alertes.append("Lua cite un début de clé « %s::%s » .. … (%s) : %s" % (p["pack"], p["prefixe"], ", ".join(p["sources"][:2]), (
                    "%d clé(s) possibles (%s%s) ; mettre dans la liste blanche celles qu'aucune carte n'utilise" % (
                        len(p["cles"]), ", ".join(p["cles"][:4]), "…" if len(p["cles"]) > 4 else "")) if p["cles"] else "aucune clé connue ne commence ainsi"))
        # "Ability::" .. id : le nom avant « :: » est écrit et ce n'est aucun pack connu -> nom d'événement, pas un asset
        litteraux = rel["packs_litteraux"]
        res_lua["concat"] = [c for c in rel["concat"] if litteraux.get((c[0], c[1]), cfg["nom_pack"]) in packs]
        res_lua["concat_pas_des_assets"] = len(rel["concat"]) - len(res_lua["concat"])
        # clés citées pour CE pack mais inconnues de toute référence : l'asset du même nom dans les dossiers du pack devient une clé neuve
        res_lua["neuves"], res_lua["neuves_introuvables"] = [], []
        a_chercher = [d for d in res_lua.get("inconnues_detail", []) if d["pack"] == cfg["nom_pack"]]
        if a_chercher:
            index = index_paquets_du_pack(cfg, mnt)
            for d in a_chercher:
                cand = sorted(index.get(d["cle"].lower(), []), key=lambda q: (q.count("/"), q.lower()))
                if not cand:
                    res_lua["neuves_introuvables"].append(d)
                    alertes.append("Lua cite %s::%s (%s) : clé inconnue des Assets.toml et aucun asset de ce nom dans les dossiers du pack"
                                   % (d["pack"], d["cle"], ", ".join(d["sources"][:2])))
                    continue
                if len(cand) > 1:
                    alertes.append("Lua cite %s::%s : %d assets de ce nom (%s) ; retenu %s (chemin le plus court, puis ordre alphabétique)"
                                   % (d["pack"], d["cle"], len(cand), ", ".join(cand[:3]), cand[0]))
                if (mnt.fichier_source(cand[0]) or "").lower().endswith(".umap") and cand[0] not in cfg["maps"]:
                    # une carte n'entre dans le pack que par « maps » (choix explicite : une carte tire toutes ses dépendances)
                    res_lua["neuves_cartes_non_ajoutees"] = res_lua.get("neuves_cartes_non_ajoutees", []) + [d | {"paquet": cand[0]}]
                    alertes.append("Lua cite la carte %s::%s (%s) absente des Assets.toml : NON ajoutée (une carte n'entre que par « maps ») ; "
                                   "l'ajouter aux cartes si elle doit être dans ce pack" % (d["pack"], d["cle"], cand[0]))
                    continue
                res_lua["neuves"].append({"cle": d["cle"], "paquet": cand[0], "sources": d["sources"]})
                rac.setdefault(cand[0], "Lua (clé neuve) %s::%s" % (d["pack"], d["cle"]))
        for c in res_lua["concat"]:
            alertes.append("clé construite par concaténation, non résolue (à vérifier à la main) : %s:%d  %s  [%s]" % c)
    if cfg.get("_cuits_repris"):
        ref = toml_assets.lire(cfg["_toml_reference"])["entrees"] if cfg.get("_toml_reference") else {}
        rr, ra = repris.racines_a_cuire(cfg, mnt, lambda q: dans_pack(cfg, q), ref, (res_lua or {}).get("resolues", []))
        for q, raison in rr.items():
            rac.setdefault(q, raison)
        alertes += ra
    return {"paquets": rac, "lua": res_lua, "alertes": alertes, "liste_blanche": lb_paquets}


def index_paquets_du_pack(cfg, mnt):
    """{nom_minuscule: [paquets]} des assets des dossiers du pack (disque, hors __ExternalActors__/__ExternalObjects__)."""
    idx = {}
    for f in cfg["dossiers_pack"]:
        for q in mnt.paquets_du_dossier(("/" + f) if cfg["plugin"] else ("/Game/" + f)):
            if "/__External" in q:
                continue
            idx.setdefault(q.rsplit("/", 1)[-1].lower(), []).append(q)
    return idx
