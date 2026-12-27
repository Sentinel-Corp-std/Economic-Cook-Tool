"""Tests de la revue 0.7.6 (stdlib seule, sans Unreal, < 10 s) : un défaut corrigé = un test.  Lancer : python -m unittest discover tests"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.normpath(os.path.join(ICI, ".."))
PY = os.path.join(RACINE, "Plugins", "EconomicCookTool", "Content", "Python")
sys.path.insert(0, PY)
import eco_cook  # noqa: E402
from eco_cook import analyse, assemblage, chemins, cles, config, cuisson, disque, duree, enligne, lua, rapport, toml_assets, ue  # noqa: E402

TOML = '''[meta]
    title = "Pack"
    author = "Moi"
    version = "1.0"
[asset_pack]
    assets_requirements = []
[unreal]
    unreal_folders = [ "Dos" ]
    unreal_version = "5.7.4"
    is_plugin_content = true
[assets]
    [assets.particles]
        Rain = "Dos/FX/Rain"
    [assets.others]
        Rain = "Dos/Textures/Rain"
        T_Seul = "Dos/Textures/T_Seul"
'''


def ecrire(chemin, contenu=b"x"):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "wb") as f:
        f.write(contenu if isinstance(contenu, bytes) else contenu.encode())


def lire(chemin):
    with open(chemin, encoding="utf-8") as f:
        return f.read()


class Temporaire(unittest.TestCase):
    def setUp(self):
        self.d = chemins.norm(os.path.realpath(tempfile.mkdtemp(prefix="rev_")))
        self.addCleanup(shutil.rmtree, self.d, True)


class Projet(Temporaire):
    """Projet avec un plugin `Dos`, un faux moteur, et un faux Unreal (`ue.lancer`) qui « cuit » ce qu'on lui demande."""
    def setUp(self):
        super().setUp()
        ecrire(self.d + "/P/P.uproject", '{"EngineAssociation": "5.7"}')
        ecrire(self.d + "/P/Plugins/Dos/Dos.uplugin", "{}")
        ecrire(self.d + "/UE/Engine/Build/Build.version", '{"MajorVersion": 5, "MinorVersion": 7, "PatchVersion": 4}')
        ecrire(self.d + "/UE/Engine/Binaries/Win64/UnrealEditor-Cmd.exe")
        for a in ("Cartes/Carte.umap", "FX/Rain.uasset", "Textures/Rain.uasset", "A/X.uasset", "A/Y.uasset", "A/Z.uasset"):
            ecrire(self.d + "/P/Plugins/Dos/Content/" + a)
        self.mnt = chemins.Montages(self.d + "/P/P.uproject", self.d + "/UE")
        self.appels = []
        self.entraine = {}                  # {paquet demandé: [paquets cuits avec lui]}
        self.jamais = set()
        orig = ue.lancer
        ue.lancer = self.faux_unreal
        self.addCleanup(setattr, ue, "lancer", orig)

    def faux_unreal(self, cmd, journal, env=None, echo=True):
        sortie = next(x for x in cmd if x.startswith("-OutputDir="))[11:]
        demandes = [x[9:] for x in cmd if x.startswith("-PACKAGE=")] + [m for x in cmd if x.startswith("-map=") for m in x[5:].split("+")]
        self.appels.append(sorted(demandes))
        os.makedirs(sortie + "/P", exist_ok=True)
        for p in demandes + [y for x in demandes for y in self.entraine.get(x, [])]:
            if p not in self.jamais:
                b = sortie + "/P/Plugins/Dos/Content/" + p.split("/", 2)[2]
                ecrire(b + (".umap" if "Carte" in p else ".uasset"))
                ecrire(b + ".uexp", b"DXBC")
        ecrire(journal, "LogCook: Packages Cooked: %d\n" % len(demandes))
        return 0

    def cfg(self, **plus):
        c = config.charger(None, {"uproject": self.d + "/P/P.uproject", "nom_pack": "mon-pack", "dossiers_pack": ["Dos"], "plugin": True,
                                  "maps": ["/Dos/Cartes/Carte"], "sortie": self.d + "/sortie", "travail": self.d + "/travail"})
        c.update(plus)
        os.makedirs(self.d + "/travail", exist_ok=True)
        return config.completer(c)

    def cuire(self, cfg, racines=()):
        return cuisson.cuire(cfg, self.mnt, cfg["uproject"], list(racines), self.d + "/travail")

    def assembler(self, cfg, cu, **an):
        a = {"lua": {}, "liste_blanche": [], "classes": {}, "liste_blanche_lua": {}, "alertes": []} | an
        return a, assemblage.assembler(cfg, self.mnt, cu, a, self.d + "/travail")


class Lots(Projet):
    def test_une_racine_deja_cuite_n_est_pas_redemandee(self):
        self.entraine = {"/Dos/A/X": ["/Dos/A/Y", "/Dos/A/Z"]}
        cu = self.cuire(self.cfg(lot_max_caracteres=20), ["/Dos/A/X", "/Dos/A/Y", "/Dos/A/Z"])
        self.assertEqual(self.appels, [["/Dos/A/X", "/Dos/Cartes/Carte"]], "1 lot au lieu de 3")
        self.assertEqual((cu["manquantes"], cu["cartes_manquantes"]), ([], []))

    def test_racines_independantes_toutes_demandees_et_manquantes_signalees(self):
        self.jamais = {"/Dos/A/Y", "/Dos/Cartes/Carte"}
        cu = self.cuire(self.cfg(lot_max_caracteres=20), ["/Dos/A/X", "/Dos/A/Y", "/Dos/A/Z"])
        self.assertEqual(len(self.appels), 3)
        self.assertEqual(cu["manquantes"], ["/Dos/A/Y"])
        self.assertEqual(cu["cartes_manquantes"], ["/Dos/Cartes/Carte"])

    def test_rien_a_cuire_refuse(self):
        with self.assertRaises(SystemExit):
            self.cuire(self.cfg(maps=[]))
        self.assertEqual(self.appels, [], "Unreal n'est pas lancé : sans carte ni paquet, il cuirait tout le projet")
        self.cuire(self.cfg(maps=[]), ["/Dos/A/X"])
        self.assertEqual(len(self.appels), 1, "sans carte mais avec une liste blanche : permis")

    def test_un_echec_efface_la_cuisson_precedente(self):
        self.cuire(self.cfg(), ["/Dos/A/X"])
        ecrire(self.d + "/travail/cuit_lot4/vieux.uasset")
        ue.lancer = lambda *a, **k: (ecrire(a[1], "LogCook: Error: panne\n"), 1)[1]
        with self.assertRaises(SystemExit) as e:
            self.cuire(self.cfg(), ["/Dos/A/X"])
        self.assertIn("panne", str(e.exception))
        self.assertFalse(os.path.exists(self.d + "/travail/cuisson.json"), "« assembler » ne doit pas reprendre un mélange")
        self.assertFalse(os.path.exists(self.d + "/travail/cuit_lot4"))

    def test_lots_tenus_par_un_serveur_rien_n_est_efface(self):
        self.cuire(self.cfg(), ["/Dos/A/X"])
        orig = os.replace

        def refuse(a, b):
            raise PermissionError(13, "utilisé")
        os.replace = refuse
        try:
            with self.assertRaises(SystemExit) as e:
                self.cuire(self.cfg(), ["/Dos/A/X"])
        finally:
            os.replace = orig
        self.assertIn("utilisée", str(e.exception))
        self.assertTrue(os.path.isfile(self.d + "/travail/cuisson.json") and os.path.isdir(self.d + "/travail/cuit_lot1"))


class Assemblage(Projet):
    def test_bout_en_bout_cle_en_double_et_rapport(self):
        ecrire(self.d + "/ref/Assets.toml", TOML)
        cfg = self.cfg(assets_toml_reference=self.d + "/ref")
        cu = self.cuire(cfg, ["/Dos/FX/Rain", "/Dos/Textures/Rain"])
        cu["lots"][0]["n_erreurs"], cu["lots"][0]["erreurs"] = 1, ["LogCook: Error: truc"]
        an, As = self.assembler(cfg, cu, alertes=["NOTE : détail"] + ["Lua cite a::b%d" % i for i in range(250)])
        t = toml_assets.lire(As["pack"] + "/Assets.toml")
        self.assertEqual(sorted((c, s) for c, s, _b, _ch in t["lignes"]), [("Carte", "maps"), ("Rain", "others"), ("Rain", "particles")])
        R, base = rapport.ecrire(cfg, an, cu, As, 119.7, cfg["sortie"])
        md = lire(base + ".md")
        self.assertIn("ERREURS DU COOKER", md)
        self.assertLess(md.index("ERREURS DU COOKER"), md.index("Lua cite a::b0"), "les alertes graves d'abord")
        self.assertIn("autres, moins importantes", md, "une liste coupée le dit")
        self.assertIn("Durée : 2 min 00 s", md)

    def test_pack_vide_refuse_et_ancien_intact(self):
        cfg = self.cfg()
        _a, As = self.assembler(cfg, self.cuire(cfg))
        cfg2 = self.cfg(dossiers_pack=["Autre"])
        with self.assertRaises(SystemExit) as e:
            self.assembler(cfg2, self.cuire(cfg))
        self.assertIn("VIDE", str(e.exception))
        self.assertTrue(os.path.isfile(As["pack"] + "/Assets.toml"))
        self.assertFalse(os.path.exists(As["pack"] + ".tmp_eco"))

    def bloquer(self, refus):
        """os.replace refuse (PermissionError) quand refus(source, cible) est vrai, comme Windows sur un fichier ouvert."""
        orig, dormir = os.replace, assemblage.time.sleep

        def faux(a, b):
            if refus(chemins.norm(a), chemins.norm(b)):
                raise PermissionError(13, "utilisé")
            return orig(a, b)
        os.replace, assemblage.time.sleep = faux, lambda s: None

        def rendre():
            os.replace, assemblage.time.sleep = orig, dormir
        self.addCleanup(rendre)
        return rendre

    def test_pack_ouvert_par_un_serveur_tout_reste(self):
        cfg = self.cfg()
        cu = self.cuire(cfg)
        self.assembler(cfg, cu)
        _a, As = self.assembler(cfg, cu)
        rendre = self.bloquer(lambda a, b: a == As["pack"])
        with self.assertRaises(SystemExit) as e:
            self.assembler(cfg, cu)
        self.assertIn("assembler", str(e.exception))
        self.assertTrue(os.path.isdir(As["pack"]) and os.path.isdir(As["pack_precedent"]))
        rendre()
        self.assembler(cfg, cu)

    def test_bascule_ratee_au_milieu_l_ancien_pack_revient(self):
        cfg = self.cfg()
        cu = self.cuire(cfg)
        _a, As = self.assembler(cfg, cu)
        rendre = self.bloquer(lambda a, b: a.endswith(".tmp_eco"))
        with self.assertRaises(OSError):
            self.assembler(cfg, cu)
        self.assertEqual(sorted(os.listdir(cfg["sortie"])), ["mon-pack"], "ancien pack à sa place, aucun reste")
        rendre()
        os.replace(As["pack"], As["pack"] + ".bascule_eco")          # processus tué au milieu de la bascule
        self.assembler(cfg, cu)
        self.assertEqual(sorted(os.listdir(cfg["sortie"])), ["mon-pack", "mon-pack.precedent"])

    def test_precedent_ouvert_le_nouveau_pack_est_en_place(self):
        cfg = self.cfg()
        cu = self.cuire(cfg)
        self.assembler(cfg, cu)
        rendre = self.bloquer(lambda a, b: b.endswith(".precedent"))
        _a, As = self.assembler(cfg, cu)
        self.assertTrue(os.path.isfile(As["pack"] + "/Assets.toml"))
        self.assertTrue(any(".precedent" in a for a in As["alertes"]))
        rendre()
        self.assembler(cfg, cu)
        self.assertEqual(sorted(os.listdir(cfg["sortie"])), ["mon-pack", "mon-pack.precedent"])

    def test_cle_deux_fois_dans_la_meme_section(self):
        ecrire(self.d + "/ref/Assets.toml", TOML.replace('        T_Seul = "Dos/Textures/T_Seul"', '        Rain = "Dos/A/X"'))
        cfg = self.cfg(assets_toml_reference=self.d + "/ref")
        cu = self.cuire(cfg, ["/Dos/FX/Rain", "/Dos/Textures/Rain", "/Dos/A/X"])
        _a, As = self.assembler(cfg, cu)
        t = toml_assets.lire(As["pack"] + "/Assets.toml")
        self.assertEqual(t["doublons"], [])
        self.assertEqual([x[3] for x in t["lignes"] if x[1] == "others"], ["Dos/A/X"], "la dernière gagne, comme avant")
        self.assertTrue(any("écrite deux fois" in a for a in As["alertes"]))

    def test_assembler_compare_a_la_cuisson_pas_a_une_analyse_refaite(self):
        cfg = self.cfg(maps=["/Dos/Cartes/Carte", "/Game/Ailleurs/Carte2"])
        ecrire(self.d + "/P/Content/Ailleurs/Carte2.umap")
        self.cuire(cfg, ["/Dos/A/Y"])
        cfg["liste_blanche"]["paquets"] = ["/Dos/A/Y", "/Dos/A/X"]
        ecrire(self.d + "/travail/analyse.json", json.dumps({"liste_blanche_lua": {"/Dos/A/X": "", "/Dos/A/Y": ""}}))
        R = analyse.recharger(cfg, self.d + "/travail", self.mnt)
        self.assertTrue(any("/Dos/A/X" in a and "relancer" in a for a in R["alertes"]), R["alertes"])
        self.assertTrue(any("CARTE HORS DU PACK" in a for a in R["alertes"]))

    def test_dossiers_du_pack_nettoyes(self):
        self.assertEqual(self.cfg(dossiers_pack=["Dos/", "/Game/Autre", "dos\\"[:3]])["dossiers_pack"], ["Dos", "Autre", "dos"])

    def test_ancien_pack_reduit_a_son_toml_pas_de_gain_invente(self):
        ecrire(self.d + "/ancien/mon-pack/Assets.toml", TOML)
        cfg = self.cfg(ancien_pack=self.d + "/ancien/mon-pack")
        cu = self.cuire(cfg)
        an, As = self.assembler(cfg, cu)
        R, base = rapport.ecrire(cfg, an, cu, As, 1, cfg["sortie"])
        self.assertEqual(R["avant"], {})
        self.assertNotIn("- gain", lire(base + ".md"))


class Coherence(Projet):
    def test_case_plugin_a_l_envers(self):
        al, absents = config.incoherences(self.cfg(plugin=False), self.mnt)
        self.assertEqual(absents, ["Dos"])
        self.assertTrue(any("plugin : true" in a for a in al), al)
        self.assertEqual(config.incoherences(self.cfg(), self.mnt), ([], []))

    def test_plugin_moteur_dans_un_pack_de_contenu(self):
        ecrire(self.d + "/P/Content/Jeu/a.uasset")
        al, _ = config.incoherences(self.cfg(plugin=False, dossiers_pack=["Jeu"], moteur_inclus=["Water"]), self.mnt)
        self.assertTrue(any("pack à part" in a for a in al), al)

    def test_reglage_inconnu_et_chaine_au_lieu_de_liste(self):
        ecrire(self.d + "/c.json", json.dumps({"map": ["/Game/A"], "maps": "/Game/B.B", "uproject": "x"}))
        c = config.charger(self.d + "/c.json")
        self.assertTrue(any("map" in n for n in c["_notes"]))
        self.assertEqual(c["maps"], ["/Game/B.B"])
        self.assertEqual(chemins.paquet_propre("/Script/Engine.World'/Game/M/Carte.Carte'"), "/Game/M/Carte")

    def test_config_illisible_message_clair(self):
        ecrire(self.d + "/c.json", "{ faux")
        for p in (self.d + "/c.json", self.d + "/absent.json"):
            with self.assertRaises(SystemExit):
                config.charger(p)

    def test_versions_identiques(self):
        self.assertEqual(json.loads(lire(os.path.join(RACINE, "Plugins/EconomicCookTool/EconomicCookTool.uplugin")))["VersionName"], eco_cook.__version__)


class Montes(unittest.TestCase):
    PACKS = {"mon-pack": {"plugin": True, "unreal_folders": ["Dos", "Vieux"]}, "z-eau": {"plugin": True, "unreal_folders": ["Water"]},
             "a-autre": {"plugin": True, "unreal_folders": ["Water"]}, "base": {"plugin": True, "unreal_folders": ["B"], "requirements": ["Z-Eau"]}}

    def cfg(self, **plus):
        return {"nom_pack": "mon-pack", "plugin": True, "dossiers_pack": ["Dos"], "moteur_inclus": [], "prerequis": ["base"], "superposer": False} | plus

    def test_prerequis_de_prerequis(self):
        self.assertEqual(analyse.montages_fournis(self.cfg(), self.PACKS)["/water"], ("z-eau", True))
        self.assertIsNone(analyse.alerte_montage(self.cfg(), "/Water", 3, self.PACKS))

    def test_ancienne_version_du_pack_ne_compte_qu_en_superposition(self):
        self.assertNotIn("/vieux", analyse.montages_fournis(self.cfg(), self.PACKS))
        self.assertEqual(analyse.montages_fournis(self.cfg(superposer=True), self.PACKS)["/vieux"], ("mon-pack", True))


class Lua(Temporaire):
    def test_prefixe_signale_html_lu_evenement_ignore(self):
        ecrire(self.d + "/Pk/a.lua", 'local x = "mon-pack::SM_Mur_" .. n\nEvents.Call("Ability::" .. id)\nlocal P = "mon-pack"\nP = Calcul()\nlocal y = P .. "::BP_Z"\n')
        ecrire(self.d + "/Pk/ui.html", "<img src='mon-pack::T_Logo'>")
        r = lua.scanner(self.d + "/Pk")
        self.assertIn(("mon-pack", "T_Logo"), r["cles"])
        self.assertNotIn(("mon-pack", "SM_Mur_"), r["cles"])
        self.assertNotIn(("mon-pack", "BP_Z"), r["cles_concat"], "variable réaffectée par un calcul : pas devinée")
        packs = {"mon-pack": {"plugin": True, "entrees": {"SM_Mur_A": ("static_meshes", '"Dos/SM_Mur_A"', "Dos/SM_Mur_A")}}}
        self.assertEqual(lua.resoudre(r, packs)["prefixes"][0]["cles"], ["SM_Mur_A"])
        self.assertEqual(r["packs_litteraux"][("a.lua", 2)], "Ability")

    def test_commentaires_temps_lineaire(self):
        import time
        t0 = time.time()
        lua.sans_commentaires_lua("a[1] = b[2] -- c\n" * 60000)
        self.assertLess(time.time() - t0, 3)


class Analyse(Temporaire):
    def test_analyse_perimee_si_un_paquet_du_milieu_change(self):
        f = self.d + "/BP.uasset"
        ecrire(f)
        mnt = types.SimpleNamespace(fichier_source=lambda p: f)
        paquets = {"/Game/BP": {}, "/Engine/X": {}}
        for n, v in (("analyse.json", {}), ("fermeture_paquets.json", paquets),
                     ("analyse_empreinte.json", {"empreinte": "e", "heure": "h", "paquets": analyse.empreinte_paquets(mnt, paquets)})):
            ecrire(self.d + "/" + n, json.dumps(v))
        self.assertIsNotNone(analyse.analyse_fraiche(self.d, "e", mnt))
        os.utime(f, ns=(10 ** 9, 10 ** 9))
        self.assertIsNone(analyse.analyse_fraiche(self.d, "e", mnt))

    def test_croisements_paralleles(self):
        for i in range(30):
            ecrire(self.d + "/Assets/autre/Dos/%d.uasset" % i, b"\0/Dos/A/X\0" if i % 3 == 0 else b"\0/Dos/A/Garde\0")
        ecrire(self.d + "/Assets/mon-pack/Dos/a.uasset", b"\0/Dos/A/X\0")
        r = analyse.croisements({"plugin": True, "dossiers_pack": ["Dos"]}, {"Dos/Content/A/X"}, [self.d + "/Assets"], {"mon-pack"})
        self.assertEqual(r, {"autre": {"/dos/a/x": 10, "_total": 1}})

    def test_ordre_des_alertes(self):
        self.assertEqual(analyse.trier_alertes(["NOTE a", "x concaténation", "Lua cite b", "GRAVE", "GRAVE"]),
                         ["GRAVE", "Lua cite b", "x concaténation", "NOTE a"])


class Divers(Temporaire):
    def test_manifeste_powershell_utf16_et_vide(self):
        ligne = "%s  Dos/Content/a.uasset\r\n" % ("a" * 32)
        ecrire(self.d + "/m.txt", ligne.encode("utf-16"))
        self.assertIn("Dos/Content/a.uasset", enligne.lire_manifeste(self.d + "/m.txt", "p"))
        ecrire(self.d + "/v.txt", "")
        with self.assertRaises(SystemExit):
            enligne.lire_manifeste(self.d + "/v.txt", "p")

    def test_toml_guillemets_et_section_inconnue(self):
        toml_assets.ecrire(self.d + "/Assets.toml", {"title": 'Le "pack"'}, [], ["Dos"], "5.7", True, {"nouvelle": [("A", '"Dos/A"')]})
        t = toml_assets.lire(self.d + "/Assets.toml")
        self.assertEqual((t["title"], t["entrees"]["A"][0]), ("Le 'pack'", "nouvelle"))
        try:
            import tomllib
            tomllib.loads(t["texte"])
        except ImportError:
            pass

    def test_place_disque(self):
        self.assertEqual(disque.place_insuffisante(1, {"travail": self.d + "/pas/encore"}), [])
        self.assertEqual(len(disque.place_insuffisante(1 << 60, {"travail": self.d, "sortie": self.d})), 1, "même disque : une seule alerte")

    def test_duree_arrondie(self):
        self.assertEqual(duree.lisible(119.7), "2 min 00 s")

    def test_cle_absente_du_pack_sans_plantage(self):
        e, R = cles.planifier({"A": ("others", '"Seul"', "Seul")}, False, lambda c: False)
        self.assertEqual((R["total"], len(R["retirees"])), (0, 1))


class Commande(Temporaire):
    def lancer(self, *a):
        return subprocess.run([sys.executable, "-I", os.path.join(PY, "cuisson_map.py"), *a], capture_output=True, text=True, encoding="utf-8",
                              env=os.environ | {"PYTHONIOENCODING": "utf-8"})

    def travail(self):
        ecrire(self.d + "/travail/" + ue.MARQUEUR_TRAVAIL)
        return self.d + "/travail"

    def test_nettoyer_refuse_un_pack_fini_dedans(self):
        t = self.travail()
        ecrire(t + "/sortie/mon-pack/" + assemblage.MARQUEUR)
        self.assertNotEqual(self.lancer("nettoyer", "--travail", t).returncode, 0)
        self.assertTrue(os.path.isdir(t + "/sortie/mon-pack"))

    def test_nettoyer_refuse_une_cuisson_en_cours(self):
        t = self.travail()
        ecrire(t + "/.verrou", str(os.getpid()))
        r = self.lancer("nettoyer", "--travail", t)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("en cours", r.stderr)

    def test_nettoyer_garde_les_sources_rangees_dans_le_travail(self):
        t = self.travail()
        ecrire(t + "/repris/Mont/Content/a.uasset")
        ecrire(self.d + "/c.json", json.dumps({"uproject": self.d + "/P/P.uproject", "travail": t, "cuits_repris": [{"dossier": t + "/repris/Mont", "montage": "Mont"}]}))
        r = self.lancer("nettoyer", "--config", self.d + "/c.json")
        self.assertIn("cuits_repris", r.stderr)
        self.assertTrue(os.path.isfile(t + "/repris/Mont/Content/a.uasset"))

    def test_un_dossier_personnel_n_est_pas_adopte(self):
        import importlib
        cm = importlib.import_module("cuisson_map")
        ecrire(self.d + "/perso/analyse.json")
        self.assertFalse(cm._ressemble_a_un_travail(self.d + "/perso"))
        ecrire(self.d + "/perso/cuisson.json")
        self.assertTrue(cm._ressemble_a_un_travail(self.d + "/perso"))

    def test_nettoyer_par_la_config(self):
        t = self.travail()
        ecrire(self.d + "/P/P.uproject", "{}")
        ecrire(self.d + "/c.json", json.dumps({"uproject": self.d + "/P/P.uproject", "travail": t, "sortie": self.d + "/sortie"}))
        self.assertEqual(self.lancer("nettoyer", "--config", self.d + "/c.json").returncode, 0)
        self.assertFalse(os.path.exists(t))
        self.assertNotEqual(self.lancer("nettoyer").returncode, 0, "rien à nettoyer : le dire")

    def test_sortie_et_verificateur_controles_avant_de_cuire(self):
        ecrire(self.d + "/c.json", json.dumps({"uproject": self.d + "/P.uproject", "travail": self.d + "/t"}))
        self.assertIn("--sortie", self.lancer("cuire", "--config", self.d + "/c.json").stderr)
        self.assertIn("--verifier", self.lancer("cuire", "--config", self.d + "/c.json", "--sortie", self.d + "/s", "--verifier", "absent.exe").stderr)
        self.assertFalse(os.path.exists(self.d + "/t"))

    def test_verrou(self):
        import importlib
        cm = importlib.import_module("cuisson_map")
        t = self.travail()
        ecrire(t + "/.verrou", "999999999")            # lancement arrêté net : verrou périmé repris
        cm.verrouiller(t)
        self.assertEqual(lire(t + "/.verrou"), str(os.getpid()))
        autre = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            ecrire(t + "/.verrou", str(autre.pid))
            with self.assertRaises(SystemExit):
                cm.verrouiller(t)
        finally:
            autre.kill()
            autre.wait()

    @unittest.skipIf(os.name == "nt", "faux vérificateur en script")
    def test_verificateur_arguments_et_plantage(self):
        import importlib
        cm = importlib.import_module("cuisson_map")
        exe = self.d + "/verif.sh"
        ecrire(exe, '#!/bin/sh\necho "$@"\nexit ${CODE_ESSAI:-0}\n')
        os.chmod(exe, 0o755)
        ecrire(self.d + "/UE/Engine/Build/Build.version", '{"MajorVersion": 5, "MinorVersion": 5, "PatchVersion": 1}')
        mnt = types.SimpleNamespace(moteur=self.d + "/UE", version="")
        a = types.SimpleNamespace(verifier=exe, tolerer="/Game/ThirdPerson, Input")
        As = {"pack": "PK", "alertes": []}
        r = cm.verifier_imports(a, {"packs_assets": ["A1", "A2"]}, mnt, As)
        self.assertEqual(r["sortie"].split(), ["PK", "--moteur", self.d + "/UE", "--version", "UE5_5", "--packs", "A2", "--packs", "A1", "--tolerer", "ThirdPerson,Input"])
        os.environ["CODE_ESSAI"] = "134"
        try:
            cm.verifier_imports(a, {"packs_assets": []}, mnt, As)
        finally:
            del os.environ["CODE_ESSAI"]
        self.assertIn("n'a pas pu tourner", As["alertes"][0])


class Fenetre(unittest.TestCase):
    """Contrôle du source (pas de compilation ici) : ce que la fenêtre écrit doit être connu de la config."""
    def test_reglages_de_la_fenetre_connus(self):
        src = lire(os.path.join(RACINE, "Plugins/EconomicCookTool/Source/EconomicCookToolEditor/Private/SCuissonWindow.cpp"))
        ecrits = set(re.findall(r'J->Set\w+Field\(TEXT\("(\w+)"\)', src))
        self.assertGreater(len(ecrits), 10)
        self.assertEqual(ecrits - set(config.DEFAUT), set())
        bloc = src[src.index("Affiches = {"):]
        self.assertEqual(ecrits, set(re.findall(r'TEXT\("(\w+)"\)', bloc[:bloc.index("};")])), "réglages gardés = ceux que la fenêtre n'écrit pas")


if __name__ == "__main__":
    unittest.main()
