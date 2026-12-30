# Politique Git et deploiement de Wikidebates

## Branches de reference

- `main` est la branche canonique et la branche par defaut de `wikidebates-mediawiki-farm`, `wikidebates-core` et `wikidebates-veforall` (verification GitHub du 23 novembre 2026).
- Toute nouvelle pull request de maintenance vise `main`. Utiliser une branche de travail courte, puis preferer des tags de publication non deplaces aux branches stables datees.
- Ne pas supprimer automatiquement les branches historiques ou de travail : verifier leur utilisation dans les deploiements, les PR ouvertes et les autres chantiers. Une branche fusionnee par squash peut diverger de `main` sans contenir de changements a rejouer.
- Le serveur `dialectica` a ete verifie sur `main` le 23 novembre 2026 ; son commit doit etre releve de nouveau avant tout deploiement, car d'autres chantiers publient en parallele sur GitHub. Les declencheurs `push` historiques ont ete retires de Flow, PageForms et du controle du sous-module Wikidebates ; les controles sur `main`, `pull_request` et `workflow_dispatch` (quand il existe) sont conserves.
- Le workflow Interlanguage cible `main`, les pull requests modifiant ses fichiers et `workflow_dispatch` ; le declencheur `push` de la branche historique `wikidebates-REL1_43-stable-2026-07-09` a ete retire le 23 novembre 2026. La branche elle-meme est conservee jusqu'a verification complete de ses usages externes.

## Protections GitHub

Le 23 novembre 2026, un ruleset `protect-main` actif existe dans chacun des trois depots principaux. Les trois rulesets :
- ciblent la branche par defaut ;
- interdisent la suppression et le force-push ;
- imposent le passage par une pull request et la resolution des fils de revue ;
- ne demandent actuellement **aucune approbation** (`required_approving_review_count: 0`) ;
- imposent les controles GitHub Actions listes ci-dessous, sans exiger la mise a jour prealable des branches de PR.

Les controles CI obligatoires sont verifies directement dans les trois rulesets `protect-main` au 23 novembre 2026. Les autres workflows restent executes selon leurs declencheurs ; leurs resultats doivent etre examines pour les changements concernes, mais ne sont pas tous des conditions administratives de fusion.

### Controles CI obligatoires actifs

Les checks suivants sont actuellement imposes aux PR par les rulesets `protect-main` ; ils proviennent de GitHub Actions :

- Ferme : `farm-baseline` (workflow `main-required-baseline.yml`, sans filtre de chemins sur les PR).
- Wikidebates Core : `php (8.4)`, `mediawiki-143 (8.4)`, `javascript` et `browser` (workflow `native-html.yml`, execute sur toutes les PR).
- L'ancien depot VEForAll conserve son historique ; les tests de l'editeur integre sont desormais dans les workflows PageForms de la ferme.

Ne pas rendre obligatoires les jobs des workflows dont l'evenement `pull_request` utilise `paths` : ils ne se lancent pas sur toutes les PR et pourraient empecher des fusions sans rapport. Les tests specialises sont conserves et leurs resultats doivent etre examines avant les fusions concernees. Modifier les rulesets dans `Settings > Rules > Rulesets > protect-main` (et non par PR), puis verifier les checks sur une PR representative. Les depots principaux suppriment automatiquement les branches apres fusion ; les branches anciennes encore presentes sont a evaluer individuellement.


### Fusion native après autorisation de la livraison (#992)

Cette règle s'applique à Farm et Core ainsi qu'aux composants publics actifs
du coordinateur : WikiSEO, Interlanguage, Vector, ReplaceText, Thanks,
ContactPage et HitCounters. La liste active est celle de DEPLOYMENT_COMPONENTS,
pas celle des anciens forks ou des prototypes.

- Activer **Allow auto-merge** au niveau du dépôt, sans modifier les rulesets,
  les protections de branches, les checks requis ni les droits de l'App.
  Cette option est une capacité, pas une autorisation générale de fusion.
- Un agent active la fusion native (méthode merge, sans --admin ni bypass)
  uniquement pour une PR de sa propre mission, explicitement approuvée pour
  livraison, non draft, sur la tête exacte revue. Il vérifie d'abord toutes les
  CI pertinentes non obligatoires, les revues et les validations spécifiques
  à la livraison : GitHub auto-merge n'attend que les conditions requises.
  Si l'unique attente reste un check obligatoire comme farm-preflight ou
  deployment-ready, il active auto-merge au lieu de demander une seconde
  intervention après la fin des tests. Ne jamais anticiper une recette de
  production, un contrôle spécialisé ou une approbation encore manquants.
- Ne pas activer auto-merge sur les drafts de validation, les PR des autres
  chantiers, ni les candidats Farm deploy-coordinated/ et releases MediaWiki
  gérés par le coordinateur. Le coordinateur conserve leur fusion exacte.
- Sur une PR de livraison autorisée, vérifier le résultat de l'activation
  et consigner le SHA de la tête. Désactiver auto-merge avant toute modification
  de cette tête ; refaire la revue et les validations avant de le réactiver.
  Ne pas assimiler attente de créneau, tests en cours et
  réussite de la livraison. Aucun déploiement serveur n'est déclenché par
  la seule activation de cette option.

Exemple sur une PR autorisée, une fois les autres validations terminées :

```sh
gh pr merge NUMERO --repo wikidebates/NOM_DU_DEPOT --auto --merge --match-head-commit SHA_REVU
```

## Développement sobre et cycle de vie des PR

Cette procédure complète les protections ci-dessus et s'applique aux travaux
de développement Wikidebates (Core #552, Farm #992). Elle ne remplace ni les
contrats propres aux composants ni les décisions éditoriales et autorisations
de publication ou de production.

### Avant de développer ou de reprendre

1. Rechercher par besoin fonctionnel dans les tickets, PR ouvertes **et fermées**,
   branches, code et docs canoniques des dépôts concernés. Examiner les travaux
   déjà fusionnés, les preuves réutilisables et, lorsque pertinent, les versions
   effectivement installées. Un résultat de recherche absent ou une case
   décochée ne prouve pas l'absence de fonctionnalité ; signaler les accès manquants.
2. Dans le ticket ou la PR de référence, consigner brièvement les références
   utiles, l'existant, le delta nécessaire, le responsable et les dépendances.
   Réutiliser une branche pertinente après vérification de sa tête et de ses
   usages ; ne pas modifier une branche d'un autre chantier sans coordination.
   Une PR nouvelle est justifiée seulement par un delta distinct, livrable ou
   expérimental utile, non couvert par un travail existant.
3. Démontrer le besoin avant d'ajouter un service, un workflow, un script ou
   un contrat. Mutualiser les mécanismes communs (CI, verrous, supervision,
   reçus, reprise, diagnostics) sans élargir ni confondre les droits. Préférer
   compléter l'infrastructure actuelle. En cas de bénéfice incertain, mesurer
   au moyen des outils existants ou différer ; ne pas inventer d'indicateurs.
4. Dimensionner le raisonnement, les appels aux outils et la validation au
   risque. Lire les résultats avec les identités exactes, grouper les opérations
   et éviter les campagnes intermédiaires inutiles. Réutiliser un test uniquement
   si l'arbre/commit, les dépendances, les entrées, l'environnement et la durée
   de validité pertinents n'ont pas changé. Une preuve locale ou historique
   ne remplace jamais un check obligatoire ni une recette de production.
   Les changements transversaux, de sécurité, de données, permission ou
   déploiement exigent la couverture élargie applicable. Aucun gain de quota,
   de temps ou d'énergie ne justifie une régression ou un contournement.

### Suivre et décider dans les artefacts existants

Pour une PR humaine, utiliser son modèle existant s'il convient ; compléter
la description ou le ticket de référence avec les champs utiles suivants,
sans dupliquer un registre ou imposer ce modèle aux PR générées :

- **Objet / type** : livraison, expérimentation (hypothèse, critère de décision)
  ou validation seule (TEST ONLY, ne pas fusionner) ; références et delta.
- **État / responsable / prochaine action** : motif concret du brouillon,
  dépendance référencée, conditions de sortie et personne ou mécanisme chargé
  de la prochaine étape. Un report explicite précise son motif et son déclencheur.
- **Décision** : distinguer approuvé à réaliser, candidat validé en attente
  d'arbitrage, blocage technique, dépendance, report et autorisation de fusion,
  de déploiement ou d'activation. Lier la décision du propriétaire, son périmètre,
  ses éventuelles conditions et les éléments qui restent à faire. Réutiliser une
  autorisation applicable ; ne pas la déduire d'un test vert ou la généraliser à
  un autre périmètre. Une décision ultérieure contradictoire prévaut.
- **Preuves** : tête/base ou arbre exact, contrôles et liens, résultats,
  limites et dépendances ; distinguer code fusionné, installé et recetté
  en production, avec les SHA/reçus pertinents. Ne jamais fabriquer une preuve.

Sortir un brouillon livrable lorsque les changements et critères de sortie
sont satisfaits, la tête est stable, les revues et tests pertinents sont passés
et les autorisations applicables sont acquises. Appliquer la procédure de
fusion native protégée ci-dessus ; attendre le coordinateur pour ses candidats.
Une validation seule est clôturée après conservation des preuves, sans fusion.
Une expérimentation est clôturée avec sa conclusion ou reprise sous un objectif
livrable justifié. La fusion n'implique ni installation ni activation.

Après une intégration, rechercher les PR ouvertes qui recouvrent le besoin,
comparer leurs apports au code canonique (pas seulement titre, chemins, SHA ou
similarité technique). Distinguer équivalence totale, partielle,
fonctionnalité distincte et obsolescence. Pour une intégration partielle,
récupérer les seuls apports utiles avec leurs tests et dépendances. Clôturer
un doublon seulement après avoir lié la livraison de remplacement, justifié la
décision et conservé les preuves et branches nécessaires. Ne jamais clôturer
automatiquement sur un rapprochement heuristique.

En attente de CI, consulter les états de la tête pertinente et examiner les
échecs ; ne pas relancer un run identique sans cause ou changement. Poursuivre
les actions indépendantes ; conserver le lien direct, le blocage et la suite
dans le chantier si l'observation doit attendre. Ne pas réarbitrer une décision
déjà prise sans nouvel élément. À la fin, consigner les seuls résultats acquis
et les tâches résiduelles dans les tickets concernés ; les règles permanentes
restent dans cette politique, non sous forme de cases à cocher éternelles.

## Sous-modules et reproductibilite

- Le depot de la ferme contient 53 gitlinks enregistres au 23 novembre 2026, dont un sous-module d'outillage Docker facultatif sous `extensions/CrawlerProtection/build`.
- Les gitlinks epinglent les commits deployables ; la valeur `branch` de `.gitmodules` n'actualise pas ces commits.
- `extensions/Wikidebates` est epingle a son commit dans le git tree de la ferme, avec `branch = main` dans `.gitmodules`. Lire le SHA reel avec `git ls-tree HEAD extensions/Wikidebates`. VEForAll est integre dans PageFormsWikidebates et ne possede plus de gitlink dans la ferme.
- Ne jamais executer `git submodule update --remote` lors d'un deploiement. Les changements de SHA passent par des PR explicites et des tests.
- Ne pas retirer un sous-module ou modifier son URL sans avoir etabli ses usages en production et dans les scripts.

## Branches par defaut des forks d'extensions

Le 23 novembre 2026, les branches par defaut GitHub ont ete alignees sur les branches d'integration declarees dans `.gitmodules` :

- `MinervaNeue` : `integration-REL1_43-1.43.11` (prive).
- `wikidebates-replacetext-custom` : `integration-REL1_43-1.43.11`.
- `wikidebates-contactpage` : `integration-REL1_43-1.43.11`.
- `wikidebates-hitcounters` : `integration-master-1.43.11`.

Les 53 sous-modules restent epingles a leurs SHA : changer la branche par defaut n'actualise aucun gitlink. Les branches d'integration peuvent evoluer apres l'audit sans changer les gitlinks de la ferme. Comparer les SHA au moment d'un deploiement plutot que de conserver un nombre de commits d'avance dans ce document.

Six forks publics (`wikidebates-mediawiki-vector`, `wikidebates-thanks`, `wikidebates-replacetext-custom`, `wikidebates-contactpage`, `wikidebates-hitcounters`, `wikidebates-comments`) disposent d'un ruleset actif `protect-default` cible sur la branche par defaut. Ces regles bloquent les suppressions et les force-push, tout en permettant les mises a jour fast-forward. Les rulesets des depots prives `MinervaNeue` et `CrawlerBurstProtection` ne sont pas disponibles dans le plan GitHub actuel.

Le sous-module `extensions/Comments` pointe vers `wikimedia/mediawiki-extensions-Comments`, et non le depot `wikidebates-comments`. Ne pas archiver ce dernier sur ce seul constat : exclure aussi les autres usages (serveurs, scripts, clients externes) avant archivage.

## Rationalisation et suppression des branches

- Ne jamais confondre **PR fermee** et **PR fusionnee** : une PR fermee sans fusion peut conserver un correctif ou un essai qui n'est pas dans la branche canonique. La branche ne devient candidate au retrait qu'apres examen explicite de son contenu et de sa decision de cloture.
- Une branche de PR **fusionnee** n'est qu'une candidate au retrait : verifier qu'elle n'est referencee ni par un clone de production/preproduction, ni par un script de deploiement, un cron, une sauvegarde, un workflow ou un outil externe. Une comparaison Git divergente peut simplement refleter un merge/squash, sans suffire a elle seule a autoriser la suppression.
- Conserver les branches par defaut, les branches historiques encore utilisees, les branches d'integration des sous-modules et les branches de PR ouvertes. Ne pas supprimer des fichiers source ou modifier des gitlinks sous pretexte de nettoyer des references Git.
- Pour les depots ou les branches de PR sont exclusivement ephemeres, privilegier le reglage GitHub **Settings > General > Pull Requests > Automatically delete head branches**. Ce reglage supprime les branches de travail *apres fusion*, pas les commits deja integres dans la branche cible. Ne pas l'activer sans verifier les usages de branches durables comme tetes de PR.
- Verification GitHub du 23 novembre 2026 : la suppression automatique est active pour la ferme, `wikidebates-core`, `wikidebates-veforall` et `wikidebia-project`; elle est inactive pour les huit autres depots de l'organisation, dont `MinervaNeue` et `CrawlerBurstProtection`. Le connecteur GitHub ne modifie pas ce reglage d'administration : toute activation doit etre faite explicitement dans les parametres du depot.
- L'audit GitHub n'etablit pas l'absence d'usages **sur le serveur**. En cas d'impossibilite de les verifier, reporter la suppression et documenter l'incertitude dans l'issue de suivi, plutot que de detruire une branche potentiellement utilisee.

## CI et deploiement

Les workflows couvrent notamment PHP 8.4, Flow, PageForms, Interlanguage, le cache HTML, l'integration interextensions, les sous-modules epingles, Composer et les audits publics en lecture seule. La CI ne remplace pas une validation FR/EN sur le serveur.

Le depot GitHub et le serveur `dialectica` sont deux environnements distincts. Une fusion vers `main` ne deploye rien. Avant toute synchronisation du serveur :

1. Relever `git status -sb`, les fichiers modifies et les fichiers non suivis, y compris dans les sous-modules.
2. Comparer le commit local et le commit `main` vise, ainsi que les gitlinks attendus.
3. Preserver les modifications locales et fichiers non suivis avant toute operation ; ne pas utiliser `git reset --hard`, `git clean` ni `git submodule update --force` comme raccourci.
4. Effectuer ensuite une mise a jour controlee vers un SHA valide, puis `git submodule update --init --recursive` uniquement lorsque l'absence de conflit local est etablie.
5. Verifier les configurations, les tests et les deux wikis publics. Ne pas modifier `LocalSettings.php`, les crons, la base de donnees ni les caches lors d'une simple synchronisation Git.

Les scripts d'inspection en lecture seule sont a privilegier avant le deploiement. Les sous-modules optionnels doivent etre distingues des dependances indispensables.

### Verrou commun de deploiement sur dialectica

Les deploiements de CrawlerBurstProtection prennent deja un verrou exclusif
prive sous `/home/users/webmaster/.cache/wikidebates-deploy-staging`.
Pour les autres operations de deploiement, sous webmaster et depuis la racine
MediaWiki, utiliser le meme verrou autour de **toute la procedure revue** :

```sh
python3 maintenance/withFarmDeploymentLock.py -- bash /chemin/prive/procedure-revue.sh
```

Le wrapper ne choisit pas les commandes, ne fait pas de pull automatique et
n'ecrase aucune modification locale. Il execute exactement la commande fournie,
conserve son code de sortie et refuse la concurrence (code 75). Ne pas imbriquer
ce wrapper autour du deploiement CrawlerBurstProtection, qui prend lui-meme
le verrou. Ne jamais supprimer le fichier de verrou pour le debloquer.
Les scripts de deploiement et les interventions manuelles doivent adopter ce
wrapper pour beneficier de la coordination ; une commande Git directe reste
hors verrou. Le controle read-only existant `maintenance/inspectFarmDeployment.sh`
reste le controle de coherence de la ferme avant et apres l'intervention.
Aucun changement des crons, de la configuration de production ou des autres
mecanismes de deploiement n'est implique par l'ajout du wrapper.


## Limites du chantier

Ne pas amalgamer la rationalisation Git avec les changements fonctionnels d'Interlanguage, du cache Vector/Minerva/Lecture, de Flow, de PageForms ou d'AutoParentLink. Conserver leurs tests et leurs mecanismes de securite. Les PR correspondantes suivent leurs propres validations.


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
