# Retrait d'InterwikiExtracts

Ce lot retire uniquement le gitlink `extensions/InterwikiExtracts` et
son entrée dans `.gitmodules`. Il ne modifie ni les données SQL, ni
Composer, ni les archives, ni la configuration de production.

## Conditions impératives avant fusion

- Core #375 doit avoir été validée, fusionnée, épinglée et déployée
  par le mécanisme de coordination habituel, sans retirer l'extension.
- Tester le nouveau survol FR/EN sur Vector et Minerva : trois phrases
  de l'introduction, lien d'attribution localisé, comportement des
  articles absents, absence de requête distante au chargement initial,
  réutilisation du cache. Sur un même article, mesurer les appels froid
  et chaud à `action=wikidebateswikipediapreview`, sans vider les caches
  de production pour fabriquer une mesure froide.
- Examiner tous les wikis qui partagent le checkout, pas seulement FR/EN.
  Pour chacun, utiliser les paramètres CLI du wiki réellement configuré :

```sh
php extensions/Wikidebates/maintenance/AuditInterwikiExtractUsage.php --wiki=fr
php extensions/Wikidebates/maintenance/AuditInterwikiExtractUsage.php --wiki=en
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
- Désactiver `wfLoadExtension( 'InterwikiExtracts' )` et ses éventuels
  équivalents dans les configurations réellement utilisées, après
  sauvegarde privée. Ne pas supprimer le dossier à ce stade. Vérifier
  l'absence de l'extension chargée sur tous les wikis et le fonctionnement
  du survol natif dans un navigateur rechargé. Les versions historiques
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
