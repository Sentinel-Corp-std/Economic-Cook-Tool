"""Mode superposition : le nouveau pack est posé PAR-DESSUS le pack en ligne (seuls les fichiers nouveaux ou changés sont envoyés).

Référence des fichiers en ligne (`en_ligne`), au choix :
- un manifeste md5 tel que `md5sum` le sort sur le serveur (le plus simple : une commande, un petit fichier texte) :
    cd /chemin/Assets && find mon-pack -type f -exec md5sum {} + > md5_enligne.txt
  lignes « md5  chemin » ou « md5 *chemin » ; un préfixe commun « ./ » ou « <nom_pack>/ » est retiré ;
- ou le dossier du pack cuit (copie locale du pack en ligne) : les md5 sont calculés.
Rien n'est jamais supprimé en ligne : les fichiers en ligne que la nouvelle cuisson ne produit plus sont seulement listés.
"""
import hashlib
import os
import re
from concurrent.futures import ThreadPoolExecutor

from .chemins import norm, parcourir

_MD5 = re.compile(r"^([0-9a-fA-F]{32})\s+\*?(.+?)\s*$")
CARTE_EXT = (".umap",)
BRUIT_MAX_OCTETS = 4096          # au-delà, un écart n'est plus présenté comme du bruit probable du cooker


def md5_fichier(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(4 << 20), b""):
            h.update(b)
    return h.hexdigest()


def md5_liste(chemins):
    chemins = list(chemins)
    if not chemins:
        return {}
    with ThreadPoolExecutor(max_workers=min(16, max(4, os.cpu_count() or 4))) as ex:
        return dict(zip(chemins, ex.map(md5_fichier, chemins)))


def lire_manifeste(chemin, nom_pack=""):
    """-> {chemin_relatif: md5} ; préfixe commun « ./ » ou « nom_pack/ » retiré."""
    out = {}
    with open(chemin, "rb") as f:
        brut = f.read()
    # « ssh … > md5.txt » dans PowerShell écrit de l'UTF-16 : lu en UTF-8, aucune ligne n'était reconnue et tout passait pour nouveau
    texte = brut.decode("utf-16" if brut[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
    for ligne in texte.splitlines():
        m = _MD5.match(ligne)
        if m:
            out[norm(m.group(2))] = m.group(1).lower()
    if not out:
        raise SystemExit("en_ligne : aucune ligne « md5  chemin » dans %s (attendu : la sortie de md5sum)" % chemin)
    for pref in ("./", (nom_pack + "/") if nom_pack else None):
        if pref and out and all(k.startswith(pref) for k in out):
            out = {k[len(pref):]: v for k, v in out.items()}
    # le dossier en ligne peut porter un autre nom que le nouveau pack : c'est celui qui contient l'Assets.toml
    racines = [k[:-len("Assets.toml")] for k in out if k.endswith("/Assets.toml")]
    if "Assets.toml" not in out and len(racines) == 1 and all(k.startswith(racines[0]) for k in out):
        out = {k[len(racines[0]):]: v for k, v in out.items()}
    return out


class EnLigne:
    """Fichiers du pack en ligne : manifeste md5 ou dossier."""

    def __init__(self, source, nom_pack=""):
        self.source = norm(source)
        self.dossier = self.source if os.path.isdir(source) else None
        if self.dossier:
            self.fichiers = {rel: None for rel, _p, _t in parcourir(source)}      # md5 calculé à la demande
        elif os.path.isfile(source):
            self.fichiers = lire_manifeste(source, nom_pack)
        else:
            raise SystemExit("référence en ligne introuvable (ni manifeste md5 ni dossier) : " + source)
        self._min = {k.lower(): k for k in self.fichiers}

    def genre(self):
        return "dossier" if self.dossier else "manifeste md5"

    def a(self, rel):
        return rel.lower() in self._min

    def md5(self, rel):
        k = self._min.get(rel.lower())
        if k is None:
            return None
        if self.fichiers[k] is None and self.dossier:
            self.fichiers[k] = md5_fichier(self.dossier + "/" + k)
        return self.fichiers[k]

    def calculer(self, rels):
        """Calcule d'avance, en parallèle, les md5 de ces fichiers (référence = dossier)."""
        if self.dossier:
            k = [self._min[r.lower()] for r in rels if r.lower() in self._min]
            h = md5_liste([self.dossier + "/" + x for x in k if self.fichiers[x] is None])
            self.fichiers.update({x: h[self.dossier + "/" + x] for x in k if self.fichiers[x] is None})

    def chemin_local(self, rel):
        k = self._min.get(rel.lower())
        return (self.dossier + "/" + k) if (k and self.dossier) else None


def octets_differents(a, b):
    """(n octets différents, écart de taille) entre deux fichiers ; lecture par blocs."""
    ta, tb = os.path.getsize(a), os.path.getsize(b)
    n = 0
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(4 << 20), fb.read(4 << 20)
            if not x and not y:
                break
            m = min(len(x), len(y))
            if x[:m] != y[:m]:
                # ou exclusif sur tout le bloc d'un coup : les octets non nuls sont ceux qui diffèrent (un octet à la fois : ~0,3 s par bloc)
                n += m - (int.from_bytes(x[:m], "little") ^ int.from_bytes(y[:m], "little")).to_bytes(m, "little").count(0)
            n += abs(len(x) - len(y))
    return n, tb - ta


def delta(pack, en_ligne, autres_copies=(), ignorer=(".eco_cook_map",)):
    """Compare le nouveau pack aux fichiers en ligne.
    autres_copies : dossiers locaux qui peuvent contenir la version en ligne d'un fichier (ancien pack, .precedent) : servent à mesurer
    le nombre d'octets qui diffèrent quand la référence n'est qu'un manifeste.
    -> dict(nouveaux, changes [{chemin, octets, bruit, detail}], identiques, a_envoyer [(md5, taille, chemin)], inutiles [chemin], ...)"""
    pack = norm(pack)
    fichiers, tailles = {}, {}
    for rel, p, t in parcourir(pack):
        if rel not in ignorer:
            fichiers[rel], tailles[rel] = p, t
    produits = {k.lower() for k in fichiers}
    md5_n = md5_liste(fichiers.values())
    en_ligne.calculer(fichiers)
    R = {"reference": en_ligne.source, "reference_genre": en_ligne.genre(), "fichiers_pack": len(fichiers),
         "fichiers_en_ligne": len(en_ligne.fichiers), "nouveaux": [], "changes": [], "identiques": 0, "a_envoyer": [], "octets_a_envoyer": 0}
    for rel in sorted(fichiers):
        p = fichiers[rel]
        h = md5_n[p]
        t = tailles[rel]
        if not en_ligne.a(rel):
            R["nouveaux"].append(rel)
        else:
            h_l = en_ligne.md5(rel)
            if h_l == h:
                R["identiques"] += 1
                continue
            info = {"chemin": rel, "octets": t, "detail": "contenu différent", "bruit": False}
            cand = [en_ligne.chemin_local(rel)] + [norm(d) + "/" + rel for d in autres_copies if d]
            for c in cand:
                if c and os.path.isfile(c) and md5_fichier(c) == h_l:
                    n, dt = octets_differents(c, p)
                    info["octets_differents"] = n
                    info["ecart_taille"] = dt
                    if dt == 0 and n <= BRUIT_MAX_OCTETS and rel.lower().endswith((".umap", ".uexp", ".ubulk")):
                        info["bruit"] = True
                        info["detail"] = "changé (bruit probable : %d octets diffèrent)" % n
                    else:
                        info["detail"] = "changé (%d octets diffèrent, écart de taille %+d)" % (n, dt)
                    break
            else:
                if rel.lower().endswith(CARTE_EXT) or rel.lower().rsplit(".", 1)[0] + ".umap" in produits:
                    info["detail"] = "changé (carte : le cooker change quelques octets à chaque cuisson ; version en ligne absente en local, écart non mesuré)"
            R["changes"].append(info)
        R["a_envoyer"].append((h, t, rel))
        R["octets_a_envoyer"] += t
    # en ligne mais plus produit par cette cuisson : gardé en ligne (superposition), listé
    R["en_ligne_non_produits"] = sorted(k for k in en_ligne.fichiers if k.lower() not in produits and k not in ignorer)
    return R


def ecrire(R, dossier, nom_pack):
    """Écrit a_envoyer.txt (« md5 taille chemin »), en_ligne_non_produits.txt ; renvoie les chemins."""
    os.makedirs(dossier, exist_ok=True)
    a = norm(dossier) + "/a_envoyer_%s.txt" % nom_pack
    with open(a, "w", encoding="utf-8", newline="\n") as f:
        for h, t, rel in R["a_envoyer"]:
            f.write("%s %d %s\n" % (h, t, rel))
    b = norm(dossier) + "/en_ligne_non_produits_%s.txt" % nom_pack
    with open(b, "w", encoding="utf-8", newline="\n") as f:
        f.write("# fichiers présents en ligne que cette cuisson ne produit pas : GARDÉS en ligne (superposition), jamais supprimés par l'outil\n")
        for rel in R["en_ligne_non_produits"]:
            f.write(rel + "\n")
    return a, b
