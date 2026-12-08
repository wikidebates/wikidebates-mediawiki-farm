# Retrait d'InterwikiExtracts

Ce lot retire uniquement le gitlink `extensions/InterwikiExtracts` et
son entrée dans `.gitmodules`. Il ne modifie ni les données SQL, ni
Composer, ni les archives, ni la configuration de production.

## Conditions impératives avant fusion

- Core #375 doit avoir été validée, fusionnée, épinglée et déployée
  par le mécanisme de coordination habituel, sans retirer l'extension.
- Tester le nouveau survol FR/EN sur Vector : extrait demandé de trois phrases
  (découpage HTML approximatif de TextExtracts) de l'introduction, lien d'attribution localisé, comportement des
  articles absents, absence de requête distante au chargement initial,
  réutilisation du cache. Sur un même article, mesurer les appels froid
  et chaud à `action=wikidebateswikipediapreview`, sans vider les caches
  de production pour fabriquer une mesure froide.
  Sur Minerva, vérifier la présence et la destination des liens Wikipédia
  ordinaires : le démarrage Vector est seul à charger le module de survol.
  Ne pas exiger une infobulle au survol sur Minerva, notamment sur écran tactile.
- Examiner tous les wikis qui partagent le checkout, pas seulement FR/EN.
  Pour chacun, utiliser les paramètres CLI du wiki réellement configuré :

```sh
for wiki in fr en de es it pt; do
	php maintenance/run.php ./extensions/Wikidebates/maintenance/AuditInterwikiExtractUsage.php --wiki="$wiki" || break
done
```

  Les identifiants ci-dessus sont des exemples : contrôler la langue et
  la base indiquées dans chaque rapport. L'inventaire est en lecture
  seule, sur les révisions courantes et tous leurs slots ; aucun appel
  externe ni rendu de page. Exiger `full_current_scan=true` et examiner
  toutes les lignes candidates (y compris les noms construits
  dynamiquement). Vérifier que les archives sont non transclusibles.
  L'absence de correspondance lexicale ne prouve pas l'absence de tout
  appel dynamique : vérifier également scripts, configurations, modules
  et intégrations externes. Conserver les rapports hors de la racine web.
- Sur le wiki anglais, le relevé approfondi de 9 219 pages ne montre
  aucune dépendance SQL de transclusion pour les anciens modèles.
  Le seul appel identifié hors des deux modèles est l'exemple du
  formulaire `Form:See also on Wikipedia`. Après avoir vérifié que le
  remplacement natif est déployé, modifier uniquement cet exemple
  (vérifier le wikicode courant, révision observée 10964) :

```wikitext
{{Indentation
|title=Example
|content=<div class="bandeau-section wk-icon-before wk-icon-wikipedia hover-top navigation-not-searchable">See also <span class="hover-wikipedia">[https://en.wikipedia.org/wiki/Universal_basic_income Universal basic income]</span> on Wikipedia</div>
}}
```

  Conserver tous les champs PageForms, notamment
  `Debate[wikipedia-articles]`, `Wikipedia article` et `page`.
  Vérifier l'affichage du formulaire et l'édition des articles sans
  altérer les autres champs. Puis déplacer les deux modèles, sans
  laisser de redirection et sans supprimer aucune révision :

  - `Template:See also Wikipedia` vers `Archive:Template:See also Wikipedia`.
  - `Template:Wikipedia link hover` vers `Archive:Template:Wikipedia link hover`.

  Ne pas écraser une destination existante ; conserver le wikicode
  original et tout son historique. Vérifier la non-transclusibilité de
  l'espace Archive. Conserver les modèles de données `Wikipedia article`,
  `Wikipedia link` et `Lien Wikipédia`, ainsi que les styles CSS.
  Relancer l'audit bilingue de Core #382 sur les six éditions après
  archivage. Les références dans les archives et les styles de
  `MediaWiki:Common.css` sont attendues ; aucun appel actif ne doit
  subsister. Les dépendances SQL sont un indice, pas une preuve
  exhaustive. Le formulaire doit rester fonctionnel.

- Dans le formulaire français `Formulaire:Voir aussi sur Wikipédia`,
  remplacer aussi l'appel obsolète de l'exemple (signalé par le
  propriétaire du wiki) :

```wikitext
{{Exemple|{{Voir aussi Wikipédia|https://fr.wikipedia.org/wiki/Revenu_de_base|Revenu de base}}}}
```

  par :

```wikitext
{{Exemple|1=<div class="bandeau-section wk-icon-before wk-icon-wikipedia hover-top navigation-not-searchable">Voir aussi <span class="hover-wikipedia">[https://fr.wikipedia.org/wiki/Revenu_de_base Revenu de base]</span> sur Wikipédia</div>}}
```

  Le paramètre positionnel explicite `1=` est indispensable : les
  attributs HTML contiennent des signes `=` qui, sinon, font interpréter
  la valeur comme un paramètre nommé du modèle Exemple. Vérifier le
  rendu effectif du lien après correction.
  Conserver tous les champs du formulaire et vérifier son affichage.
  Core #382 complète l'audit #379 avec les noms français, les variantes
  longues des modèles dans les deux langues, leurs transclusions SQL et
  l'inventaire des titres des modèles eux-mêmes, y compris les archives.
  Les noms des formulaires ne sont pas assimilés aux titres des modèles.
  Si le modèle français est encore actif, ne l'archiver qu'après
  vérification de ses autres consommateurs ; ne jamais supprimer son
  historique. Ne pas écraser une archive déjà existante. Utiliser cet
  audit bilingue enrichi (et non la première version de #379) pour
  vérifier le retrait sur les six éditions.

- Le rapport bilingue du 8 décembre (42 861 pages, six éditions,
  identités stables, aucune erreur, aucune dépendance SQL) confirme
  que les seuls anciens modèles encore actifs identifiés sont
  `Modèle:Voir aussi Wikipédia` (FR), `Template:See also Wikipedia`
  et `Template:Wikipedia link hover` (EN). Après validation du rendu
  des deux formulaires, déplacer aussi le modèle FR vers
  `Archive:Modèle:Voir aussi Wikipédia`, sans redirection et en
  préservant toutes ses révisions. Vérifier que la destination est libre.
  Ce rapport atteste les SHA du checkout Ferme et Core, mais pas le
  fonctionnement PHP-FPM ni l'absence de références externes. Le lien
  d'exemple français doit être testé après la correction `1=`.
  Le propriétaire a ensuite confirmé le bon fonctionnement des deux
  formulaires. L'archivage des trois modèles et l'absence de chargement
  après désactivation restent à attester par un nouveau rapport.

- Désactiver `wfLoadExtension( 'InterwikiExtracts' )` et ses éventuels
  équivalents dans les configurations réellement utilisées, après
  sauvegarde privée. Ne pas supprimer le dossier à ce stade. Vérifier
  l'absence de l'extension chargée sur tous les wikis et le fonctionnement
  du survol natif sur Vector et des liens ordinaires sur Minerva dans un
  navigateur rechargé. Les versions historiques
  des modèles restent conservées en base, mais leur ancien rendu
  exécutable n'est pas garanti après retrait.
- Confirmer l'absence de dépendance restante et le bon fonctionnement
  avec l'extension désactivée avant de fusionner le présent lot.
  Resynchroniser la branche sur la Ferme contenant le nouveau Core,
  puis contrôler le résultat du coordinateur et les tests.

## Retrait physique après validation

Respecter le verrou de déploiement commun et la politique Git de la
Ferme. Vérifier le commit installé, les gitlinks, le commit de retrait
à déployer, les configurations et leurs sauvegardes. Avant la mise à
jour, inspecter l'ancien sous-module :

```sh
git -C extensions/InterwikiExtracts status --porcelain=v1 --untracked-files=all --ignored
git -C extensions/InterwikiExtracts rev-parse HEAD
git ls-tree HEAD extensions/InterwikiExtracts
```

N'autoriser la désinitialisation que si le dossier est propre (y compris
fichiers non suivis et ignorés), le SHA correspond au gitlink et aucun
site ne le charge. Sinon conserver les fichiers et traiter l'écart.
Dans la procédure revue et verrouillée, avant la mise à jour fast-forward
vers le commit de retrait :

```sh
git submodule deinit -- extensions/InterwikiExtracts
```

Ne pas employer `--force`, `git clean`, ni `rm -rf`. Conserver les
objets Git du sous-module pour un retour arrière. Appliquer ensuite le
déploiement normal (mise à jour fast-forward du SHA validé puis
`git submodule update --init --recursive`), vérifier à nouveau les
sous-modules et les wikis. Si un dossier résiduel non vide existe,
l'inspecter séparément au lieu de l'effacer aveuglément.

Contrôler l'absence du gitlink, de son entrée dans `.gitmodules` et
du dossier de code actif, l'absence de chargement dans PHP-FPM et CLI,
les survols et les journaux d'erreurs. Aucun changement de schéma :
InterwikiExtracts 4.5 enregistre un hook de parseur et des messages,
pas de tables propres. Les entrées interwiki Wikipédia sont conservées
pour les liens ordinaires.

En cas de problème après désactivation, restaurer la configuration
sauvegardée tant que l'ancien code est présent. Après retrait physique,
restaurer également la référence et les fichiers de l'ancienne extension
par le mécanisme de retour arrière coordonné. Aucun retour arrière par
réécriture de `main`.

Ce lot Git ne réalise pas lui-même les opérations sur le serveur.

## État des vérifications du 8 décembre 2026

Le propriétaire a fourni les rapports complets : 42 861 pages courantes sur
six éditions, inventaires stables, aucune erreur, dépendance SQL ou référence
dynamique détectée. Les trois derniers modèles ont été archivés en conservant
les identifiants 29, 456 et 478. Les références CSS et les archives non
transclusibles sont à conserver. Les six éditions ne chargent plus
InterwikiExtracts, en CLI ni selon les réponses HTTP siteinfo. Quatre appels
à l’API native de prévisualisation FR/EN ont réussi. Ces contrôles ne prouvent
pas le fonctionnement du client navigateur. La recette Vector/Minerva reste
à confirmer avant fusion, puis le retrait physique doit suivre la procédure
verrouillée ci-dessus. L’anomalie de latence est suivie séparément dans Core
#385. HTMLTags a déjà été retiré du dépôt par Ferme #563 ; aucun fichier de
production n’a été supprimé par ces PR.
