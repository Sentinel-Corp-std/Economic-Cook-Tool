"""Cuisson ciblée des maps (nanos world) : ligne de commande de EconomicCookTool. Python 3.11+ ; aucune dépendance.

  python cuisson_map.py analyser --config cfg.json
  python cuisson_map.py cuire    --config cfg.json     (analyse + cuisson + assemblage + rapport)
  python cuisson_map.py lua      --config cfg.json     (relevé des clés pack::Asset seulement, sans Unreal)
  python cuisson_map.py assembler --config cfg.json    (refait pack + Assets.toml + rapport depuis le travail déjà cuit, sans Unreal)
  python cuisson_map.py nettoyer --config cfg.json     (supprime le dossier de travail et la copie légère ; ou --travail / --copie-legere)
Tout peut aussi se donner en options (--uproject, --map, --sortie ... voir --help).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

if sys.version_info < (3, 11):
    sys.exit("Python 3.11 ou plus récent est nécessaire (ici %d.%d) ; celui d'Unreal convient : <UE>/Engine/Binaries/ThirdParty/Python3/Win64/python.exe"
             % sys.version_info[:2])

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)

from eco_cook import analyse, assemblage, config, cuisson, disque, duree, rapport, ue  # noqa: E402
from eco_cook.chemins import Montages, norm, octets_lisibles  # noqa: E402


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["analyser", "cuire", "lua", "assembler", "nettoyer"])
    p.add_argument("--config")
    p.add_argument("--uproject")
    p.add_argument("--moteur")
    p.add_argument("--map", action="append", dest="maps", help="paquet de carte, ex. /Game/Maps/MaCarte (répétable)")
    p.add_argument("--liste-blanche", dest="lb_fichier", help="fichier texte : un paquet ou dossier par ligne")
    p.add_argument("--ajouter", action="append", dest="lb_paquets", help="paquet ou dossier à ajouter (répétable)")
    p.add_argument("--lua", help="dossier Packages/ d'un serveur nanos")
    p.add_argument("--packs-assets", action="append", dest="packs_assets", help="dossier Assets/ d'un serveur (répétable)")
    p.add_argument("--ancien-pack", help="dossier d'un pack CUIT existant (clés, tailles avant, garde-fou des shaders)")
    p.add_argument("--assets-toml-reference", dest="assets_toml_reference",
                   help="Assets.toml (ou dossier qui le contient) : source de clés sans pack cuit (ex. copie de l'Assets.toml en ligne)")
    p.add_argument("--superposer", action="store_true", default=None,
                   help="mode superposition : garder les clés dont le fichier est en ligne, lister les seuls fichiers à envoyer")
    p.add_argument("--en-ligne", dest="en_ligne", help="superposition : manifeste md5 (md5sum) ou dossier du pack en ligne")
    p.add_argument("--cuits-repris", action="append", dest="cuits_repris", metavar="DOSSIER=MONTAGE",
                   help="dossier de fichiers déjà cuits sans source, repris sous ce montage (fermeture des imports des clés) ; "
                        "répétable, par ordre de priorité")
    p.add_argument("--avant-pack", action="append", dest="avant_packs", help="pack comptabilisé dans « avant » (répétable)")
    p.add_argument("--sortie")
    p.add_argument("--travail")
    p.add_argument("--nom-pack")
    p.add_argument("--dossiers", action="append", dest="dossiers_pack")
    p.add_argument("--plugin", action="store_true", default=None)
    p.add_argument("--moteur-inclus", action="append", dest="moteur_inclus")
    p.add_argument("--copie-legere", help="cuire dans une copie légère du projet (jonctions) à cet emplacement")
    p.add_argument("--sans-ddc-materiaux", action="store_true", default=None)
    p.add_argument("--verifier", help="exe du vérificateur d'imports (verifier_pack.exe) lancé sur le pack écrit")
    p.add_argument("--tolerer", help="racines tolérées par le vérificateur, séparées par des virgules (ex. /Game/ThirdPerson,/Game/Input) ; transmis à --verifier ; remplace la liste d'office")
    p.add_argument("--reanalyser", action="store_true", help="avec « cuire » : refaire l'analyse même si une analyse fraîche existe dans le dossier de travail")
    p.add_argument("--garder", action="store_true", help=argparse.SUPPRESS)    # sans effet : rien n'est supprimé d'office
    return p


def fusion(a):
    s = {"uproject": a.uproject, "moteur": a.moteur, "maps": a.maps, "lua": a.lua, "packs_assets": a.packs_assets,
         "ancien_pack": a.ancien_pack, "avant_packs": a.avant_packs, "sortie": a.sortie, "travail": a.travail, "nom_pack": a.nom_pack,
         "dossiers_pack": a.dossiers_pack, "plugin": a.plugin, "moteur_inclus": a.moteur_inclus, "copie_legere": a.copie_legere,
         "sans_ddc_materiaux": a.sans_ddc_materiaux, "assets_toml_reference": a.assets_toml_reference, "superposer": a.superposer,
         "en_ligne": a.en_ligne, "cuits_repris": a.cuits_repris}
    cfg = config.charger(a.config, s)
    cfg.setdefault("avant_packs", [])
    if a.lb_fichier:
        cfg["liste_blanche"]["fichier"] = a.lb_fichier
    if a.lb_paquets:
        cfg["liste_blanche"]["paquets"] = list(cfg["liste_blanche"].get("paquets", [])) + a.lb_paquets
    return cfg


def _pid_vivant(pid):
    """Le processus `pid` tourne-t-il, et est-ce bien un Python ? (Windows redonne vite le numéro d'un processus fini à un autre programme.)"""
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH", "/FO", "CSV"], capture_output=True, text=True, errors="replace")
        return '"%d"' % pid in r.stdout and "python" in r.stdout.lower()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _occupant(dossier):
    """Numéro du processus vivant qui tient le verrou de ce dossier, sinon 0."""
    try:
        with open(dossier + "/.verrou", encoding="utf-8") as f:
            pid = int(f.read().split()[0])
    except (ValueError, IndexError, OSError):
        return 0
    return pid if pid != os.getpid() and _pid_vivant(pid) else 0


def verrouiller(dossier, nom="dossier de travail"):
    """Un seul lancement par dossier de travail ou copie légère (deux cuissons dans le même dossier plantent le cooker)."""
    import atexit
    f = dossier + "/.verrou"
    for _ in range(5):
        try:
            with open(f, "x", encoding="utf-8") as h:      # création exclusive : deux lancements au même instant ne passent pas tous les deux
                h.write("%d" % os.getpid())
            break
        except FileExistsError:
            pid = _occupant(dossier)
            if pid:
                raise SystemExit("refus : %s %s déjà utilisé par le processus %d (verrou %s)" % (nom, dossier, pid, f))
            time.sleep(0.2)                                # verrou d'un lancement arrêté net, ou pas encore rempli par l'autre
            if not _occupant(dossier) and os.path.exists(f):
                os.remove(f)
    else:
        raise SystemExit("refus : verrou %s impossible à prendre" % f)
    atexit.register(lambda: os.path.exists(f) and os.remove(f))


_SIGNES_TRAVAIL = ("analyse.json", "analyse_entree.json", "cuisson.json", "assemblage.json", ".verrou")


def _ressemble_a_un_travail(d):
    """Dossier non vide sans marqueur : créé par une version antérieure de l'outil (cuit_lotN, analyse.json...) ?"""
    noms = os.listdir(d)       # un seul analyse.json ne prouve rien : « nettoyer » effacerait ensuite un dossier personnel
    return any(re.fullmatch(r"cuit_lot\d+", n) for n in noms) or sum(n in _SIGNES_TRAVAIL for n in noms) >= 2


def proteges(cfg):
    """Ce qu'un dossier de travail ou une copie légère ne doit jamais être ni contenir."""
    p = lambda x: os.path.abspath(x) if x else ""  # noqa: E731
    return [("le dossier du projet", p(os.path.dirname(p(cfg.get("uproject"))) if cfg.get("uproject") else "")), ("le .uproject", p(cfg.get("uproject"))),
            ("le dossier de sortie", p(cfg.get("sortie"))), ("l'ancien pack", p(cfg.get("ancien_pack")))]


def sources(cfg):
    """Dossiers et fichiers fournis par l'utilisateur dans la config : « nettoyer » ne doit pas les emporter s'ils sont rangés dans le travail."""
    L = [(k, cfg.get(k)) for k in ("lua", "en_ligne", "assets_toml_reference")]
    L += [(k, x) for k in ("packs_assets", "avant_packs", "en_ligne_copies", "dossiers_plugins_en_plus") for x in cfg.get(k) or []]
    L += [("cuits_repris", x.get("dossier") if isinstance(x, dict) else str(x).split("=")[0]) for x in cfg.get("cuits_repris") or []]
    L.append(("liste blanche", (cfg.get("liste_blanche") or {}).get("fichier")))
    return [("%s (réglage de la config)" % k, os.path.abspath(x)) for k, x in L if x]


def nettoyer(a):
    """Supprime le dossier de travail et la copie légère. Jamais à travers une jonction (ue.supprimer_copie_legere retire les liens d'abord et
    refuse s'il en reste), et seulement un dossier que l'outil a créé (marqueur), sans pack fini dedans et sans cuisson en cours."""
    cfg = fusion(a) if a.config else {k: getattr(a, k) for k in ("uproject", "sortie", "ancien_pack", "travail", "copie_legere")}
    cibles = [(lib, norm(os.path.abspath(cfg[k])), marq) for lib, k, marq in (
        ("copie légère", "copie_legere", ue.MARQUEUR_COPIE), ("dossier de travail", "travail", ue.MARQUEUR_TRAVAIL)) if cfg.get(k)]
    if not cibles:
        raise SystemExit("nettoyer : donner --config, --travail ou --copie-legere")
    for lib, d, _m in cibles:
        ue.refuser_dossier_dangereux(d, lib, proteges(cfg) + sources(cfg))
        pid = _occupant(d)
        if pid:
            raise SystemExit("refus : %s %s est utilisé par une cuisson en cours (processus %d)" % (lib, d, pid))
        for r, ds, fs in os.walk(d):
            if assemblage.MARQUEUR in fs:
                raise SystemExit("refus : %s %s contient un pack fini (%s) : le déplacer d'abord" % (lib, d, norm(r)))
            ds[:] = [x for x in ds if not ue.est_lien(os.path.join(r, x))]      # les jonctions de la copie mènent au vrai projet
    for lib, d, marq in cibles:
        print("%s %s : %s" % (lib, d, "%s libérés" % octets_lisibles(ue.supprimer_copie_legere(d, marq)) if os.path.isdir(d) else "déjà absent"))


def verifier_imports(a, cfg, mnt, As):
    """Lance le vérificateur CUE4Parse sur le pack écrit. Code 0 : rien ne manque ; 2 : défauts ; autre : il n'a pas pu tourner."""
    cmd = [a.verifier, As["pack"], "--moteur", mnt.moteur]
    m = re.match(r"(\d+)\.(\d+)", ue.version_moteur(mnt) or "")
    if m:
        cmd += ["--version", "UE%s_%s" % m.groups()]
    for d in reversed(cfg["packs_assets"]):       # le vérificateur cherche d'abord dans le DERNIER donné (l'ancien ne gardait que lui) : le premier de la config
        cmd += ["--packs", d]
    if a.tolerer:
        cmd += ["--tolerer", ",".join(re.sub(r"(?i)^/?Game/", "", x.strip()).strip("/") for x in a.tolerer.split(",") if x.strip())]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        code, texte = r.returncode, (r.stdout + r.stderr)[-1500:]
    except OSError as e:
        code, texte = -1, str(e)
    if code:
        As["alertes"].append("VÉRIFICATEUR D'IMPORTS : défauts trouvés, NE PAS poser ce pack ; détail au rapport" if code == 2 else
                             "VÉRIFICATEUR D'IMPORTS : il n'a pas pu tourner (code %d), le pack n'est PAS vérifié ; détail au rapport" % code)
    return {"code": code, "sortie": texte}


def preparer(cfg, a):
    cfg = config.completer(cfg)
    if not cfg["travail"]:
        raise SystemExit("--travail requis (dossier sur un disque avec de la place, ex. D:\\cuisson)")
    cfg["travail"] = norm(os.path.abspath(cfg["travail"]))
    protege = proteges(cfg)
    ue.refuser_dossier_dangereux(cfg["travail"], "dossier de travail", protege)
    if cfg["copie_legere"]:
        ue.refuser_dossier_dangereux(os.path.abspath(cfg["copie_legere"]), "copie légère", protege)
    marq = cfg["travail"] + "/" + ue.MARQUEUR_TRAVAIL
    if os.path.isdir(cfg["travail"]) and os.listdir(cfg["travail"]) and not os.path.isfile(marq) and not _ressemble_a_un_travail(cfg["travail"]):
        raise SystemExit("refus : le dossier de travail %s n'est pas vide et n'a pas été créé par cet outil (pas de %s) : donner un dossier neuf"
                         % (cfg["travail"], ue.MARQUEUR_TRAVAIL))
    os.makedirs(cfg["travail"], exist_ok=True)
    if not os.path.isfile(marq):
        with open(marq, "w", encoding="utf-8") as f:
            f.write("dossier de travail écrit par economic-cook-tool ; peut être supprimé avec « nettoyer --travail »\n")
    verrouiller(cfg["travail"])
    return cfg


def projet_de_travail(cfg):
    proj = _projet_de_travail(cfg)
    if cfg["copie_legere"]:
        verrouiller(os.path.dirname(proj), "copie légère")
    return proj


def _projet_de_travail(cfg):
    if cfg["copie_legere"]:
        d = norm(os.path.abspath(cfg["copie_legere"]))
        if os.path.exists(d + "/" + os.path.basename(cfg["uproject"])):     # le .uproject est écrit en dernier : copie complète
            return d + "/" + os.path.basename(cfg["uproject"])
        if os.path.isdir(d) and os.path.isfile(d + "/" + ue.MARQUEUR_COPIE):
            print("copie légère incomplète (création interrompue) : refaite", flush=True)
            ue.supprimer_copie_legere(d, ue.MARQUEUR_COPIE)
        print("copie légère :", d, flush=True)
        return ue.creer_copie_legere(cfg["uproject"], d)
    return cfg["uproject"]


def main():
    for flux in (sys.stdout, sys.stderr):        # la fenêtre lit les deux : sans cela les messages de refus arrivent avec des accents cassés
        flux.reconfigure(encoding="utf-8")
    a = parser().parse_args()
    if a.action == "nettoyer":
        return nettoyer(a)
    cfg = fusion(a)
    t0 = time.time()
    if a.action == "lua":
        cfg = config.completer(cfg)
        mnt = Montages(cfg["uproject"], cfg["moteur"] or None, cfg["dossiers_plugins_en_plus"])
        packs = config.inventaire(cfg)
        r = config.racines_supplementaires(cfg, mnt, packs)
        lr = r["lua"] or {}
        print(json.dumps({"paquets_ajoutes": r["paquets"], "alertes": r["alertes"],
                          "lua": {k: v for k, v in lr.items() if k not in ("resolues", "concat", "inconnues", "inconnues_detail")},
                          "resolues_par_concatenation": ["%s::%s  %s" % (x["pack"], x["cle"], ", ".join(x["sources"][:2]))
                                                         for x in lr.get("resolues", []) if x.get("origine") == "concaténation"],
                          "concatenations_non_resolues": ["%s:%d  %s  [%s]" % tuple(c) for c in lr.get("concat", [])]},
                         indent=1, ensure_ascii=False))
        return
    if a.action in ("cuire", "assembler"):       # vérifié avant de lancer Unreal, pas après 10 minutes de cuisson
        if not cfg["sortie"]:
            raise SystemExit("--sortie requis pour %s" % a.action)
        if a.verifier and not os.path.isfile(a.verifier):
            raise SystemExit("--verifier : fichier introuvable : %s" % a.verifier)
    cfg = preparer(cfg, a)
    duree.reinitialiser()
    alertes_disque = disque.avertissements({"travail": cfg["travail"], "sortie": cfg["sortie"]} if a.action == "cuire" else {"travail": cfg["travail"]})
    for t in alertes_disque:
        print("ATTENTION", t, flush=True)
    if a.action == "assembler":
        proj = cfg["uproject"]
        mnt = Montages(proj, cfg["moteur"] or None, cfg["dossiers_plugins_en_plus"])
        R = analyse.recharger(cfg, cfg["travail"], mnt)
        try:
            with open(cfg["travail"] + "/cuisson.json", encoding="utf-8") as f:
                cu = json.load(f)
        except OSError:
            raise SystemExit("assembler : pas de cuisson.json dans %s (lancer « cuire » d'abord)" % cfg["travail"])
        manq = [l["sortie"] for l in cu["lots"] if not os.path.isdir(l["sortie"])]
        if manq:
            raise SystemExit("assembler : dossiers cuits absents : %s" % manq)
        cuites = {m.lower() for l in cu["lots"] for m in l.get("maps", [])}
        neuves = [m for m in cfg["maps"] if m.lower() not in cuites]
        if neuves:
            R["alertes"].append("CARTE(S) DEMANDÉE(S) ABSENTE(S) DE LA CUISSON REPRISE : %s : relancer « cuire »" % ", ".join(neuves))
        print("assembler : cuisson reprise de %s (%d lot(s)), sans Unreal" % (cfg["travail"], len(cu["lots"])), flush=True)
    else:
        proj = projet_de_travail(cfg)
        mnt = Montages(proj, cfg["moteur"] or None, cfg["dossiers_plugins_en_plus"])
    mnt.nom_projet = os.path.splitext(os.path.basename(cfg["uproject"]))[0]
    if a.action == "cuire":
        absents = config.incoherences(cfg, mnt)[1]
        if len(absents) == len(cfg["dossiers_pack"]) and not cfg.get("_cuits_repris") and not cfg["moteur_inclus"]:
            raise SystemExit("rien à cuire : aucun des dossiers du pack n'existe dans le projet : %s\n%s" % (
                ", ".join(absents), "\n".join(config.incoherences(cfg, mnt)[0])))
    if a.action != "assembler":
        with duree.etape("analyse"):
            R = analyse.analyser(cfg, cfg["travail"], proj, reutiliser=(a.action == "cuire" and not a.reanalyser))
    R["alertes"] = list(R.get("alertes", [])) + alertes_disque
    if a.action == "cuire":
        R["alertes"] = disque.place_insuffisante(((R.get("fermeture") or {}).get("taille_source") or 0) * 1.45,
                                                 {"travail": cfg["travail"], "sortie": cfg["sortie"]}) + R["alertes"]
    print(analyse.resume(R), flush=True)
    if a.action == "analyser":
        return
    if a.action != "assembler":
        cu = cuisson.cuire(cfg, mnt, proj, list(R["liste_blanche_lua"]), cfg["travail"])
    As = assemblage.assembler(cfg, mnt, cu, R, cfg["travail"])
    if a.verifier:
        with duree.etape("vérificateur d'imports"):
            As["verification_imports"] = verifier_imports(a, cfg, mnt, As)
    t_rap = time.time()
    rap, base = rapport.ecrire(cfg, R, cu, As, time.time() - t0, cfg["sortie"])
    d_rap = time.time() - t_rap
    print("  [durée] rapport : %s" % duree.lisible(d_rap), flush=True)
    print("pack :", As["pack"], "%d fichiers, %d octets" % (As["pack_fichiers"], As["pack_octets"]))
    if As.get("pack_precedent"):
        print("pack précédent gardé :", As["pack_precedent"])
    for l in rapport.lignes_cles(As["cles"]):
        print(l, flush=True)
    if As.get("cuits_repris"):
        for l in rapport.lignes_repris(As["cuits_repris"]):
            print(l, flush=True)
    if As.get("superposition"):
        for l in rapport.lignes_superposition(As["superposition"]):
            print(l, flush=True)
    print("rapport :", base + ".md", "| alertes :", len(rap["alertes"]))
    for al in rap["alertes"]:
        if "concaténation" not in al:
            print(al if al.startswith("NOTE") else "ALERTE " + al)
    print("durée totale : %s" % duree.lisible(time.time() - t0), flush=True)
    if a.action == "cuire":
        print("(les cuissons intermédiaires restent dans %s, pour « assembler » ; les supprimer : cuisson_map.py nettoyer --travail \"%s\")" % ((cfg["travail"],) * 2))
    v = As.get("verification_imports")
    if v and v["code"] != 0:
        # échec explicite : le pack est écrit (pour l'examiner) mais il ne doit pas être posé
        print("ÉCHEC : le vérificateur d'imports %s (code %d) : NE PAS poser ce pack ; détail dans %s.md" % (
            "signale des défauts" if v["code"] == 2 else "n'a pas pu tourner", v["code"], base), flush=True)
        sys.exit(2)


if __name__ == "__main__":
    main()
