"""Cuisson ciblée : UnrealEditor-Cmd -run=Cook -map=<cartes> + -PACKAGE=<liste blanche / Lua>, en lots, dans le dossier de travail."""
import json
import os
import re
import shutil
import subprocess
import time

from . import duree, ue
from .chemins import norm, parcourir

REGLAGES = ["-ini:Game:[/Script/UnrealEd.ProjectPackagingSettings]:bShareMaterialShaderCode=False",  # sinon matériaux gris dans nanos
            "-ini:Editor:[CookSettings]:PackagesPerGC=500"]


def decouper_lots(cfg, racines_extra):
    """Lot 1 = cartes + les premières racines ; lots suivants = racines seules (limite de longueur de ligne ~16 000 car.)."""
    lots, cour, n = [], [], 0
    for r in sorted(racines_extra):
        l = len(r) + 11
        if cour and n + l > cfg["lot_max_caracteres"]:
            lots.append(cour)
            cour, n = [], 0
        cour.append(r)
        n += l
    if cour:
        lots.append(cour)
    if not lots:
        lots = [[]]
    return [{"maps": cfg["maps"] if i == 0 else [], "paquets": p} for i, p in enumerate(lots)]


def commande(cfg, mnt, uproject_travail, lot, sortie_lot):
    c = [ue.exe_cmd(mnt), uproject_travail, "-run=Cook", "-TargetPlatform=Windows", "-unversioned", "-unattended", "-nopause",
         "-nosplash", "-NullRHI", "-NoGameAlwaysCook", "-OutputDir=" + norm(sortie_lot)] + REGLAGES
    if cfg["threads_shaders_inutilises"]:
        c.append("-ini:Engine:[DevOptions.Shaders]:NumUnusedShaderCompilingThreads=%d" % cfg["threads_shaders_inutilises"])
    if cfg["sans_ddc_materiaux"]:
        c.append("-nomaterialtranslationddc")
    if lot["maps"]:
        c.append("-map=" + "+".join(lot["maps"]))
    for p in lot["paquets"]:
        c.append("-PACKAGE=" + p)
    c += ["-stdout", "-FullStdOutLogOutput"]
    return c


def dossier_projet_cuit(sortie_lot, nom_projet):
    return norm(sortie_lot) + "/" + nom_projet


def _oublier_cuisson(dossier_travail):
    """Met la cuisson précédente hors jeu : après un échec, « assembler » reprenait l'ancien cuisson.json avec des lots à moitié refaits.
    Les lots sont renommés d'abord, supprimés ensuite : leurs fichiers sont des liens durs du pack livré, et un serveur qui l'a ouvert
    empêche Windows de les effacer. Ce qui reste est repris au lancement suivant."""
    lots = [n for n in os.listdir(dossier_travail) if re.fullmatch(r"cuit_lot\d+", n)]
    faits = []
    try:
        for n in lots:
            a, b = dossier_travail + "/" + n, "%s/vieux_%s_%d" % (dossier_travail, n, time.time_ns())
            os.replace(a, b)
            faits.append((a, b))
    except OSError as e:
        for a, b in faits:
            os.replace(b, a)
        raise SystemExit("la cuisson précédente est utilisée par un autre programme (serveur nanos ou explorateur ouvert sur %s) : le fermer et relancer ; "
                         "rien n'a été effacé [%s]" % (dossier_travail, e))
    if os.path.exists(dossier_travail + "/cuisson.json"):
        os.remove(dossier_travail + "/cuisson.json")
    for n in os.listdir(dossier_travail):
        if n.startswith("vieux_cuit_lot"):
            shutil.rmtree(dossier_travail + "/" + n, ignore_errors=True)


def est_cuit(mnt, info, paquet, cuits):
    """Le paquet est-il parmi les fichiers cuits `cuits` (chemins relatifs au lot, sans extension, en minuscules) de ce lot ?"""
    parts = paquet.strip("/").split("/", 1)
    base = mnt.dossier_cuit(info["sortie"], "/" + parts[0])
    if not base or len(parts) < 2:
        return False
    return (norm(base) + "/" + parts[1])[len(info["sortie"]) + 1:].lower() in cuits


def cuire(cfg, mnt, uproject_travail, racines_extra, dossier_travail):
    """Lance les lots. -> {'lots': [{'sortie','journal','code','racines','cuits','erreurs'}], 'manquantes': [...], 'cartes_manquantes': [...]}
    Une racine déjà cuite par un lot précédent (elle dépendait d'une autre) n'est pas redemandée : moins de lots, donc moins de démarrages d'Unreal."""
    if not cfg["maps"] and not racines_extra:
        raise SystemExit("rien à cuire : aucune carte, et rien dans la liste blanche ni le Lua (Unreal cuirait tout le projet)")
    _oublier_cuisson(dossier_travail)
    R = {"lots": [], "manquantes": [], "cartes_manquantes": [], "demandees": sorted(racines_extra)}
    restantes, cartes_restantes, deja, i = sorted(racines_extra), list(cfg["maps"]), 0, 0
    while i == 0 or restantes:
        i += 1
        lots = decouper_lots(cfg, restantes)
        lot = {"maps": cfg["maps"] if i == 1 else [], "paquets": lots[0]["paquets"]}
        prevus = i - 1 + len(lots)
        sortie = norm(dossier_travail + "/cuit_lot%d" % i)
        journal = dossier_travail + "/cuisson_lot%d.log" % i
        cmd = commande(cfg, mnt, uproject_travail, lot, sortie)
        long = len(subprocess.list2cmdline(cmd))
        print("cuisson lot %d/%d : %d carte(s), %d racines, ligne de commande %d caractères" % (i, prevus, len(lot["maps"]), len(lot["paquets"]), long), flush=True)
        if long > 15500:
            raise SystemExit("ligne de commande trop longue (%d) : baisser lot_max_caracteres" % long)
        with duree.etape("cuisson lot %d" % i):
            code = ue.lancer(cmd, journal)
        with open(journal, "r", encoding="utf-8", errors="replace") as f:
            txt = f.read()
        cuits = re.findall(r"Packages Cooked: (\d+)", txt)
        erreurs = [l for l in txt.splitlines() if "Error: " in l and "LogCook" in l or "Error: " in l and "LogShader" in l]
        info = {"lot": i, "sortie": sortie, "journal": journal, "code": code, "maps": lot["maps"], "n_racines": len(lot["paquets"]),
                "cuits": int(cuits[-1]) if cuits else None, "n_erreurs": len(erreurs), "erreurs": erreurs[:20],
                "dossier_projet": dossier_projet_cuit(sortie, mnt.nom_projet)}
        if code != 0 or not os.path.isdir(info["dossier_projet"]):
            info["echec"] = True
            R["lots"].append(info)
            raise SystemExit("cuisson du lot %d en échec (code %d, dossier %s présent=%s) : voir %s%s" % (
                i, code, info["dossier_projet"], os.path.isdir(info["dossier_projet"]), journal, "".join("\n  " + e.strip()[:300] for e in erreurs[:5])))
        R["lots"].append(info)
        # piège C2 : une racine demandée mais non cuite -> comparer aux fichiers cuits, lot par lot
        cuits = {rel.lower().rsplit(".", 1)[0] for rel, _p, _t in parcourir(sortie) if rel.endswith((".uasset", ".umap"))}
        demandees = set(lot["paquets"])
        R["manquantes"] = [r for r in R["manquantes"] if not est_cuit(mnt, info, r, cuits)]
        cartes_restantes = [c for c in cartes_restantes if not est_cuit(mnt, info, c, cuits)]
        suite = []
        for r in restantes:
            if est_cuit(mnt, info, r, cuits):
                deja += r not in demandees
            elif r in demandees:
                R["manquantes"].append(r)
            else:
                suite.append(r)
        restantes = suite
    if deja:
        print("  %d racine(s) déjà cuites par un lot précédent, non redemandées" % deja, flush=True)
    R["cartes_manquantes"] = cartes_restantes
    if R["manquantes"]:
        print("ALERTE : %d racine(s) demandée(s) NON cuites (ex. %s)" % (len(R["manquantes"]), R["manquantes"][:3]), flush=True)
    if R["cartes_manquantes"]:
        print("ALERTE : carte(s) demandée(s) NON cuites : %s" % ", ".join(R["cartes_manquantes"]), flush=True)
    with open(dossier_travail + "/cuisson.json", "w", encoding="utf-8") as f:
        json.dump(R, f, indent=1, ensure_ascii=False)
    return R
