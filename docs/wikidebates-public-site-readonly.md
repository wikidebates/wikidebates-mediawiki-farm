# Vérification publique FR et EN — lecture seule

L'outil `tests/ci/publicSiteVersionAudit.py` effectue **exactement deux requêtes HTTPS GET** vers `fr.wikidebates.org` et `en.wikidebates.org`, sur `/w/api.php?action=query&meta=siteinfo&siprop=general%7Cextensions&format=json`.

Il affiche la version MediaWiki annoncée (`generator`), le nom du wiki, la liste des **extensions publiquement déclarées** et, lorsque l'API les publie, `git-hash`, `git-branch`, `phpversion` et `phpsapi`. Ces quatre champs sont explicitement qualifiés de déclaratifs ; une valeur absente ou non conforme est signalée comme non publiée. Il produit `wikidebates-public-site-audit.json` et un résumé dans GitHub Actions. La CI de la PR utilise `--strict` pour signaler immédiatement un domaine inaccessible ou une réponse non conforme ; le workflow est aussi lançable manuellement.

Ce n'est **pas** une inspection du serveur : un SHA et une branche déclarés par MediaWiki permettent de constater un retard apparent ou un écart FR/EN, mais ne prouvent pas l'intégrité du checkout ni des sous-modules, le contenu réellement exécuté par tous les workers PHP-FPM, `LocalSettings.php`, les autres configurations, workers et cron. Les extensions absentes de la liste `siteinfo` ne sont pas nécessairement non chargées ; elles peuvent ne pas être déclarées publiquement.

Compléter impérativement par `bash maintenance/inspectFarmDeployment.sh` sur chaque serveur et par les vérifications humaines de `docs/wikidebates-deployment-readonly-audit.md`. **Ne jamais appliquer automatiquement un changement en fonction de ce rapport**.

Exclusion explicite : aucune lecture, mesure ou modification des caches SMW ni aucune purge, en cohérence avec le report de `wikidebates-core#61`.
