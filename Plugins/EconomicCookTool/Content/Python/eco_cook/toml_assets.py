"""Lecture et écriture des Assets.toml au format Forge (nanos world)."""
import os
import re

SECTIONS = ["maps", "static_meshes", "skeletal_meshes", "sounds", "animations", "particles", "materials", "blueprints", "others"]
_TITRES = {"maps": "maps", "static_meshes": "static meshes", "skeletal_meshes": "skeletal meshes", "sounds": "sounds",
           "animations": "animations", "particles": "particles", "materials": "materials", "blueprints": "blueprints",
           "others": "others"}


def lire_texte(p):
    with open(p, "rb") as f:
        return f.read().decode("utf-8", errors="replace")


def lire(chemin_toml):
    """-> dict(requirements, unreal_folders, version_unreal, plugin, entrees={cle: (section, valeur_brute, chemin)},
    lignes=[(cle, section, valeur_brute, chemin)] dans l'ordre du fichier, homonymes={cle: [(section, brut, chemin)]}, doublons=[cle]).
    Une même clé peut exister dans deux sections (Rain en particules ET en texture) : `entrees` garde la dernière, `homonymes` les autres.
    Deux fois dans la MÊME section, c'est une erreur du fichier (TOML invalide) : seule la dernière compte, la clé est listée dans `doublons`."""
    t = lire_texte(chemin_toml)
    R = {"requirements": [], "unreal_folders": [], "version_unreal": "", "plugin": False, "entrees": {}, "lignes": [], "homonymes": {}, "doublons": [], "texte": t}
    m = re.search(r"assets_requirements\s*=\s*\[(.*?)\]", t, re.S)
    if m:
        R["requirements"] = re.findall(r'"([^"]+)"', re.sub(r"#.*", "", m.group(1)))
    m = re.search(r"unreal_folders\s*=\s*\[(.*?)\]", t, re.S)
    if m:
        R["unreal_folders"] = re.findall(r'"([^"]+)"', re.sub(r"#.*", "", m.group(1)))
    m = re.search(r'unreal_version\s*=\s*"([^"]*)"', t)
    if m:
        R["version_unreal"] = m.group(1)
    R["plugin"] = re.search(r"^\s*is_plugin_content\s*=\s*true", t, re.M) is not None
    for k in ("title", "author", "version"):
        m = re.search(r'^\s*%s\s*=\s*"([^"]*)"' % k, t, re.M)
        R[k] = m.group(1) if m else ""
    vues = {}                                   # (clé, section) -> valeur, dans l'ordre du fichier
    section = None
    for ligne in t.splitlines():
        s = ligne.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"\[assets\.(\w+)\]", s)
        if m:
            section = m.group(1)
            continue
        if s.startswith("["):
            section = None
            continue
        if section:
            m = re.match(r'"?([^"=\s]+)"?\s*=\s*(.*)$', s)
            if m:
                brut = m.group(2).split(" #")[0].strip()
                ch = re.search(r'path\s*=\s*"([^"]*)"', brut) if brut.startswith("{") else re.match(r'"([^"]*)"', brut)
                if ch:
                    cle = m.group(1)
                    if vues.pop((cle, section), None):
                        R["doublons"].append(cle)
                    vues[(cle, section)] = (section, brut, ch.group(1))
    for (cle, _s), v in vues.items():
        if cle in R["entrees"]:
            R["homonymes"].setdefault(cle, []).append(R["entrees"][cle])
        R["entrees"][cle] = v
        R["lignes"].append((cle,) + v)
    return R


def chemin_vers_paquet(chemin, plugin):
    """Valeur `path` d'un Assets.toml -> nom de paquet monté : plugin -> /Plug/..., sinon /Game/..."""
    chemin = chemin.strip("/")
    return ("/" + chemin) if plugin else ("/Game/" + chemin)


def paquet_vers_chemin(paquet, plugin):
    p = paquet.strip("/")
    return p if plugin else p.split("/", 1)[1]


def _texte(s):
    """Texte entre guillemets TOML : un guillemet ou un « \\ » dans un titre rendrait le fichier illisible."""
    return str(s).replace("\\", "/").replace('"', "'")


def ecrire(chemin, meta, requirements, unreal_folders, version_unreal, plugin, entrees):
    """entrees : {section: [(cle, valeur_brute)]}. Écrit en CRLF (comme Forge)."""
    L = []
    L.append("# vault configurations")
    L.append("[meta]")
    L.append("    # friendly name")
    L.append('    title =                 "%s"' % _texte(meta.get("title", "")))
    L.append("    # contributors")
    L.append('    author =                "%s"' % _texte(meta.get("author", "")))
    L.append("    # version")
    L.append('    version =               "%s"' % _texte(meta.get("version", "0.0.1")))
    L.append("")
    L.append("# asset pack configurations")
    L.append("[asset_pack]")
    L.append("    # asset packs requirements")
    L.append("    assets_requirements = [")
    for r in requirements:
        L.append('                            "%s",' % r)
    L.append("    ]")
    L.append("")
    L.append("# unreal engine configurations")
    L.append("[unreal]")
    L.append("    # unreal engine folders to mount - the exact name of the root folders inside Content/ or Plugin/ used in Unreal")
    L.append("    unreal_folders = [")
    for f in unreal_folders:
        L.append('                            "%s",' % f)
    L.append("    ]")
    L.append("    # unreal engine version - unreal version this asset pack was compiled on")
    L.append('    unreal_version =        "%s"' % version_unreal)
    L.append("    # whether this asset pack was created as a plugin content")
    L.append("    is_plugin_content =     %s" % ("true" if plugin else "false"))
    L.append("")
    L.append("# assets files")
    L.append("[assets]")
    for s in SECTIONS + [x for x in entrees if x not in SECTIONS]:       # une section inconnue de l'outil est gardée telle quelle
        L.append("    # %s" % _TITRES.get(s, s))
        L.append("    [assets.%s]" % s)
        for cle, val in entrees.get(s, []):
            L.append("        %s = %s" % (cle, val))
        L.append("")
    with open(chemin, "wb") as f:
        f.write(("\r\n".join(L)).encode("utf-8"))


def inventaire_packs(dossiers_assets):
    """Lit tous les Assets.toml sous des dossiers « Assets » de serveurs.
    -> {pack: {'dossier', 'plugin', 'unreal_folders', 'requirements', 'entrees': {...}, 'homonymes': {...}}}"""
    out = {}
    for base in dossiers_assets:
        if not os.path.isdir(base):
            continue
        for pack in sorted(os.listdir(base)):
            t = os.path.join(base, pack, "Assets.toml")
            if os.path.isfile(t) and pack not in out:
                out[pack] = info_pack(lire(t), (base + "/" + pack).replace("\\", "/"))
    return out


def info_pack(r, dossier):
    return {"dossier": dossier, "plugin": r["plugin"], "unreal_folders": r["unreal_folders"], "requirements": r["requirements"],
            "entrees": r["entrees"], "homonymes": r["homonymes"]}


def requis_transitifs(prerequis, packs):
    """Prérequis du pack et prérequis de ces prérequis (même règle que le vérificateur d'imports). -> {nom en minuscules}"""
    par_nom = {n.lower(): i for n, i in (packs or {}).items()}
    vus, pile = set(), list(prerequis or [])
    while pile:
        n = pile.pop().lower()
        if n not in vus:
            vus.add(n)
            pile += par_nom.get(n, {}).get("requirements", [])
    return vus
