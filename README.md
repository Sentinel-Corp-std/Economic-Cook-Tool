![Sentinel Corp](assets/sentinel-corp.png)

# Economic Cook Tool

[Français](#français) · [English](#english)

## Français

**Cuis seulement ce que tes maps utilisent.** Un plugin Unreal Engine 5.7 pour les serveurs nanos world.

- Tu choisis tes maps, il trouve tous les assets dont elles ont besoin, y compris ceux cités dans ton Lua.
- Il cuit seulement ça et écrit un nouveau pack, `Assets.toml` compris. Ton ancien pack n'est jamais modifié.
- Sur nos projets, les packs ont maigri de 11 à 82 %.

**Démarrer** (Windows, avec Visual Studio et ses outils C++)

1. Compile le plugin : `RunUAT.bat BuildPlugin -Plugin="<chemin>\EconomicCookTool.uplugin" -Package="<sortie>" -TargetPlatforms=Win64`
2. Copie le résultat dans `Plugins/EconomicCookTool` de ton projet.
3. Dans Unreal : **Outils > Cuisson ciblée des maps**, puis **Analyser**, puis **Cuire**.

Tout le reste (ligne de commande, réglages, limites) est dans le [guide complet](docs/GUIDE.md).

## English

**Cook only what your maps use.** An Unreal Engine 5.7 plugin for nanos world servers.

- Pick your maps: it finds every asset they need, including the ones named in your Lua code.
- It cooks only those and writes a new pack, `Assets.toml` included. Your old pack is never modified.
- On our own projects, packs shrank by 11 to 82%.

**Get started** (Windows, with Visual Studio and its C++ tools)

1. Build the plugin: `RunUAT.bat BuildPlugin -Plugin="<path>\EconomicCookTool.uplugin" -Package="<output>" -TargetPlatforms=Win64`
2. Copy the result into your project's `Plugins/EconomicCookTool` folder.
3. In Unreal, open **Outils > Cuisson ciblée des maps**, then click **Analyser** (analyze) and **Cuire** (cook). The interface is in French.

Everything else is in the [full guide](docs/GUIDE.md) (in French).

## Licence / License

© 2026 Sentinel Corp · [PolyForm Shield 1.0.0](LICENSE.md)

Gratuit, même pour un serveur qui gagne de l'argent. Revente et outil concurrent interdits.
Free to use, even on a server that makes money. No resale, no competing tool.
