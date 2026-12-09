# Audit régulier des dépendances Git et Composer

L'inventaire du 22 novembre 2026 est suivi dans [l'issue #78](https://github.com/wikidebates/wikidebates-mediawiki-farm/issues/78) : 53 sous-modules, dont 44 externes (42 références différentes du sommet de leur branche, 2 identiques). Les neuf forks Wikidebates étaient épinglés sur leur branche suivie via le connecteur GitHub autorisé.

Le workflow `pinned-dependencies-audit.yml` produit un rapport **en lecture seule** pour les 53 gitlinks (SHA épinglé, branche suivie et SHA amont) et le workflow distinct `composer-security-audit.yml` exécute `composer audit --locked --abandoned=report` sur les versions PHP réellement verrouillées. Les résultats sont disponibles dans le résumé du job et l'artifact JSON, sans écrire de commit, déployer, purger ou changer un sous-module.

**Limites :** les branches Gerrit sont vérifiées via les miroirs Wikimedia GitHub ; ces miroirs peuvent avoir du retard. Le jeton Actions de la ferme ne peut pas accéder au fork privé MinervaNeue sans autorisation inter-dépôts. Une divergence de SHA n'est ni une preuve de faille ni une obligation de mise à jour. Les alertes de sécurité font échouer la CI. Les paquets seulement **abandonnés** sont signalés mais ne font pas échouer le job, afin de les migrer séparément ; voir l'issue #81. Toute mise à jour passe par une PR et des tests sous MediaWiki 1.43.

La branche par défaut est désormais `main` (vérifiée le 24 novembre 2026). Les audits sont quotidiens : gitlinks à 04:17 UTC, Composer à 04:37 UTC.

**Hors champ :** aucune modification des caches SMW ou de leurs options. La fraîcheur sémantique reste différée : [Wikidebates Core #61](https://github.com/wikidebates/wikidebates-core/issues/61).

## Déclencheurs lors des mises à jour de sous-modules

Depuis la PR #93, l'audit se déclenche lors de **toute modification de gitlink**, notamment `extensions/Wikidebates`, les forks `skins/*` et le gitlink imbriqué `extensions/CrawlerProtection/build`. Le filtre GitHub `extensions/*` vise un chemin de premier niveau (un gitlink), **pas** tous les fichiers PHP sous `extensions/Flow/**`, ce qui évite de lancer cet audit à chaque modification d'une extension incluse dans la ferme.

Le rapport quotidien continue de fonctionner sur `main`. Les changements ne mettent jamais automatiquement à jour de sous-modules, et n'activent aucun mécanisme de fraîcheur SMW.


## Triage amont quotidien

Le script complémentaire auditUpstreamChanges.py classe les comparaisons fast-forward : current, maintenance (traductions/outillage), runtime (code ou configuration à examiner), security (marqueur explicite de sécurité avec changements potentiellement exécutés), review (divergence, comparaison incomplète ou ancre de fork à revoir) et unavailable (accès impossible). Les comparaisons limitées par l'API ne sont pas considérées comme sûres. Un correctif de sécurité non identifié par les marqueurs peut rester classé runtime. Les fichiers de développement peuvent eux aussi avoir des vulnérabilités ; le triage ne remplace pas les audits de sécurité.

Le rapport inclut les tags stables MediaWiki 1.43.x et les nouvelles versions stables des cinq extensions Composer explicitement suivies, y compris les nouvelles majeures (une alerte par majeure candidate et majeure installée). Ce sont des candidats, pas des versions déclarées compatibles. Les vulnérabilités Composer restent traitées par l'audit dédié.

Les six ancres Wikimedia de forks personnalisés ont été relevées dans les parents de leurs commits intégrés, puis vérifiées dans les dépôts amont. Si un gitlink de fork change, revoir son ancre dans tests/ci/upstreamForkBaselines.json : ne pas faire passer une ancienne ancre pour la base du nouveau fork. HitCounters suit historiquement master ; aucun changement automatique de branche. Le fork privé MinervaNeue peut rester inaccessible au jeton de la ferme, mais sa référence amont publique est contrôlée. CrawlerBurstProtection, WikiSEO et Wikidebates sont surveillés sur leurs branches déclarées ; le rapprochement avec un éventuel amont externe n'est pas encore établi. Les miroirs Wikimedia restent consultatifs.

Les résultats complets sont dans upstream-audit.json, joint à l'artifact existant, et dans le résumé du job. Un commentaire consolidé est publié dans l'issue #78 seulement pour de nouvelles empreintes de candidats (code, sécurité, version ou vérification manuelle), sur exécution planifiée ou manuelle de main, ainsi qu'après les push sur main déjà sélectionnés par les filtres de chemins de ce workflow. Les PR ne publient jamais de commentaire. Les traductions seules, les erreurs réseau et les candidats déjà signalés ne génèrent pas de nouveaux commentaires. Les erreurs d'accès sont visibles dans le rapport ; elles ne constituent pas une preuve de sécurité. Le job de notification seul reçoit issues:write ; les PR ne publient pas de commentaire. Aucune mise à jour automatique, aucun déploiement ni changement de cache. Les workflows existants sur PR et push restent actifs.

Le gitlink facultatif extensions/CrawlerProtection/build est de l'outillage Docker : ses changements ordinaires restent consultables dans le rapport, mais ne déclenchent pas de commentaire de production. Un marqueur explicite de sécurité avec des fichiers modifiés hors des catégories mineures reste à examiner.

## Préparation des correctifs Git

Pour une extension Wikimedia officielle suivie sur REL1_43, une comparaison complète fast-forward classée security produit une proposition de patch gitlink dans upstream-security-proposals/ (manifest.json et un fichier .patch par extension). Le patch est vérifié par git apply --cached --check sur l'index courant, sans application. Avant toute PR, vérifier l'avis, l'origine Gerrit et le SHA épinglé actuel, puis appliquer le patch dans une branche de travail isolée, jamais en production. Aucune PR, fusion ou mise à jour n'est exécutée par l'audit. Les forks, branches master/main, divergences et changements non classés security ne sont pas éligibles. Les marqueurs dans les commits restent heuristiques, pas une preuve de vulnérabilité.

Les tests hors réseau vérifient aussi la proposition de patch sur un index Git temporaire (contrôle sans modification, application dans le dépôt de test et refus après changement du SHA) ainsi que la construction du commentaire et sa déduplication. Les push pertinents sur main permettent un signalement immédiat après une fusion, sans nouveau workflow périodique.


## Versions correctives stables de MediaWiki

La série supportée est **1.43**, pas une version corrective fixe. Le workflow
existant `pinned-dependencies-audit.yml` conserve son unique cron quotidien
à 04:17 UTC et ses déclencheurs manuels et push ciblés sur main. Il appelle
`mediawiki-patch-release.yml` comme workflow réutilisable, sans planification
supplémentaire. La préparation, indépendante de la réussite de l'audit des
autres dépendances, vérifie le plus grand tag officiel stable `1.43.x`
(comparaison numérique). Les PR modifiant le mécanisme continuent de tester
la préparation réelle en lecture seule, sans accès aux secrets.
Il ouvre automatiquement une PR à partir du main exact : delta officiel
appliqué en trois voies, fusion structurée des contraintes Composer existantes
sans écraser les dépendances locales, paquets officiels exacts et gitlinks officiels
REL1_43 uniquement en avance rapide. Les forks personnalisés et les composants
non installés restent inchangés. Un conflit, une divergence de dépendance,
une version hors série ou une vérification impossible bloque la publication.
Les tags alpha, bêta, RC et les autres séries ne sont jamais candidats.

La PR est créée avec le GitHub App existant, pour déclencher réellement les
workflows de PR. Le workflow appelant transmet explicitement le seul secret
DEPLOYMENT_APP_PRIVATE_KEY au workflow réutilisable sur main ; aucun héritage
global des secrets, aucun nouveau secret ni droit supplémentaire. La répétition
sur PR et la construction du candidat restent sans clé privée. Le coordinateur en mode active vérifie son auteur App, son
identité immuable (version, base et arbre), ses contrôles exacts et les
protections habituelles avant fusion. Les tests de livraison se déclenchent
également quand includes/Defines.php change. Un ticket dédié, assigné à
wikinuma et mentionnant ce compte, reste ouvert jusqu'à l'intégration dans
main ; les changements d'état et les échecs sont signalés sans commentaires
répétés. La réception des notifications dépend aussi des réglages GitHub du
compte. L'ancien audit #78 reste consultatif pour les autres dépendances.

**La fusion automatique dans main n'est pas une installation sur le serveur.**
Les forks privés, le runtime PHP et les preuves de fraîcheur du graphe
nécessitent toujours leur validation séparée et le déploiement sous verrou ;
aucun script ne modifie la production. Les références précises dans les
expériences historiques restent reproductibles. Ne pas suivre REL1_43 HEAD
directement ni installer une version majeure différente.
