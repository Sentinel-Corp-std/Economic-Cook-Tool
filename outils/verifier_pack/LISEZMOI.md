# verifier_pack : vérificateur d'imports d'un pack nanos cuit
Lit les `.uasset` cuits d'un pack (CUE4Parse, sans éditeur ni usmap) et signale tout import vers un paquet absent du pack, de ses `assets_requirements` et du moteur.
Compiler : `dotnet publish -c Release -o bin` (net10.0, paquet NuGet CUE4Parse 1.2.2.202610).
Usage : `verifier_pack.exe <dossier_pack> [--packs <racine_des_packs>]... [--moteur <racine UE>] [--tsv sortie.tsv] [--tolerer ThirdPerson,Input,...] [--ok-roots A,B] [--version UE5_7]`
`--packs` se répète si les prérequis sont dans plusieurs dossiers (le dernier donné est cherché en premier) ; `--tolerer` accepte `ThirdPerson` comme `/Game/ThirdPerson` et remplace la liste d'office.
Code retour 1 = commande mal donnée, rien n'a été vérifié ; 0 = 0 manquant (les racines tolérées sont listées « hors pack, toléré »), 2 = défauts. Pack en plugin : le dossier `Content/` n'entre pas dans le nom du paquet.
Limite : seuls les imports durs sont lus (pas les références souples) ; le serveur nanos local reste la seconde preuve.
