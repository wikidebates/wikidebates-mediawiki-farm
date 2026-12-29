# Mise à jour unique de Wikidébats

Depuis la racine de la Ferme, sous le compte webmaster :

```sh
python3 maintenance/updateWikidebates.py
```

`--check` récupère main et affiche le delta, sans changer le checkout ni
les certificats. `--rehearse` construit et observe la livraison actuellement
installée (ou la cible fusionnée indiquée par `--target`), sans approbation,
checkout ou révocation. C'est la recette préalable sur le vrai serveur.
`--target SHA` permet de viser une livraison fusionnée
précise. Sans cible, main est figé au début de la commande. Aucun
`git pull`, `composer update` ou `git submodule update --remote` additionnel.
Le mode normal vaut approbation explicite de la cible fusionnée compatible,
sans lecture du terminal ni saisie du SHA. `--interactive` conserve la
confirmation historique. Avec le protocole relationnel Core installé, un
changement de digest runtime historique ne demande pas de recertification.
Les observations FR/EN doivent cependant démontrer le même contrat relationnel
réel ; une preuve manquante ou différente arrête la commande avant le hold.
Sur un ancien Core sans protocole, la recertification runtime explicite
reste possible après revue du diff et de la CI via `--yes`. `--target SHA` reste
facultatif si l'on souhaite imposer précisément la version revue. Les migrations
non admises restent refusées même avec `--yes`.

L'ajout exact et immuable du fichier de définition
`extensions/Interlanguage/sql/mysql/tables-generated-native-witness.sql`
est admis pour le checkout du composant Interlanguage uniquement. Son empreinte
Git complète et son mode sont vérifiés dans le diff brut. Cette admission
n'exécute aucune instruction SQL, n'autorise ni modification ni suppression de
la définition et ne rend pas les autres migrations admissibles. La création
de la table privée sur le wiki source, ses droits d'accès et l'activation du
producteur restent une opération distincte, après validation explicite.
Un ancien lanceur qui ne connaît pas cette admission ne doit pas être
contourné avec `--yes` : utiliser d'abord un lanceur approuvé qui la contient.

Sur un ancien Core sans protocole relationnel, une livraison Farm/Core
strictement statique réutilise le coordinateur compatible existant. Une fois
le protocole installé, les livraisons ordinaires suivent le même parcours
staging/reprise, sans exception historique de chemin ou de SHA.
Une interruption entre le checkout Farm et Core est reprise uniquement pour
les deux extrémités exactes enregistrées. Une livraison avec PHP, autres
gitlinks ou Composer est
préparée dans un dossier privé hors webroot à partir des objets Git exacts,
y compris les sous-modules épinglés, et du verrou Composer. Les fichiers
locaux de configuration sont référencés sans les publier. Les deux
preflights par langue vérifient la base, le schéma, la capture, la revue
partagée et la stabilité du runtime cible. Le probe refuse les closures dont
l'identité dépendrait du chemin temporaire. Les fichiers de configuration et le contrat natif doivent rester inchangés.
Seule exception de régularisation Git : `LocalSettingsHooks.php` déjà installé
à l'identique (octets exacts et fichier ordinaire non exécutable) dans la cible
fusionnée. La recette ne modifie pas le fichier ; le checkout sous verrou
exclusif indexe uniquement le blob revu, puis effectue le fast-forward normal.
Les observations, empreintes de configuration et contrôles HTTP restent requis.
En cas d'interruption, la reprise admet uniquement cet index exact.
Les changements du profil de paramètres provenant du code sont affichés et
soumis à la même revue explicite ; les valeurs sensibles restent privées. Le preflight charge le code fusionné :
ce n'est pas une sandbox pour du PHP non fiable.

Examiner le diff exact et les résultats CI (et la validation du vrai
Minerva privé si applicable) avant toute approbation exceptionnelle. Le lancement ordinaire est lui-même
l'accord opérateur pour un contrat compatible. Si les deux observations
cibles satisfont encore les contrats approuvés, les deux descripteurs actifs
sont conservés à l'identique : aucun handoff natif ni nouveau descripteur.
Le manifeste de conservation lie les empreintes des descripteurs, les deux
paires Git et les preuves de préparation. Le parcours relationnel exige
les mêmes bases, schémas, captures vérifiées et sources/empreintes de revue
FR/EN avant, en staging et après checkout. Les observations complètes du
runtime restent des preuves de stabilité et de portabilité du candidat,
et la sémantique native doit rester inchangée ; elles ne servent plus à
imposer l'égalité au digest historique de maintenance. Aucun descripteur
n'est fabriqué en cas de preuve relationnelle insuffisante. La voie de
recertification/handoff historique reste réservée aux contrats anciens
ou transitions indépendamment approuvées.
Il enregistre les preuves, le runner figé et le plan avant le hold.
La préparation, les téléchargements et l'approbation ont lieu sous le
verrou partagé : le cron ordinaire peut continuer. Le verrou exclusif n'est
pris que pour la reprise du plan figé, sa revalidation et son application.
Les certificats ne sont révoqués qu'après ce point. Le coordinateur
de livraison effectue la transition, avec checkout fast-forward, mise à jour
des pins exacts, vérification des dépendances et comparaison du runtime
installé à la cible approuvée. Pour une conservation, le même journal et le
même hold exigent les revues FR/EN inchangées, l'absence de handoff et les
observations exactes avant révocation et après checkout ; une interruption
conserve le hold. La conservation ne dispense d'aucune validation
SQL/HTTP. Le lanceur Core reçoit `--retain-review` uniquement sous le hold
exact, avec absence d'intent/handoff, deux preuves relationnelles positives
et attestation effective de maintenance des relations. Les six panneaux dynamiques et les six
versions HTTP sont contrôlés, puis le hold est libéré. La surveillance du cron n'est plus bloquante après acceptation. Un diagnostic
facultatif examine uniquement les reçus privés des 450 dernières secondes,
compatibles avec les deux descripteurs actifs, bases, schémas et captures.
Le diagnostic accepte soit la preuve runtime historique, soit une vraie
preuve relationnelle et l'événement de maintenance correspondant (même
capture, zéro pending, certificat publié). Les reçus sous hold ou handoff
ne sont pas des renouvellements ordinaires. L'indicateur de preflight
`relation` signifie cette forme de preuve, pas un digest runtime artificiel.
Il ne certifie ni l'origine cron ni l'état SQL présent. Il ne remplace jamais
les contrôles SQL/HTTP du déploiement. `--verify-cron` observe à la demande
trois nouveaux renouvellements, sans installer. `--no-cron-check` désactive
le diagnostic. Les mesures monotones par phase sont conservées dans
`timings.json` dans les journaux privés existants ; les phases imbriquées
peuvent se chevaucher.

En cas d'arrêt, relancer **la même commande**. Le journal privé
`~/files/wikidebates-updates/pending.json` désigne la cible et le runner
figés, même si main a avancé. Ne jamais effacer les journaux ou holds.
Les backups et arbres Composer intermédiaires sont conservés ; un ancien
vendor reconstruit depuis le lock est explicitement distingué d'une copie.
Les arbres de staging achevés sont retirés après le reçu durable ; les
preuves et sauvegardes de vendor sont conservées. Les hooks Git locaux de
checkout sont désactivés pour ces commandes : l'outil gère lui-même Composer
et les contrôles, sans modifier la configuration Git permanente. Les protections
GitHub ne sont pas modifiées.

Limites intentionnelles : pas de migration SQL, changement de configuration
locale, changement du protocole de verrou, ajout/suppression
de gitlink ou changement de gitlink imbriqué. Une modification du lanceur
natif exige une livraison séparée, limitée au seul gitlink Core et au
lanceur CLI/tests/docs, une cible fusionnée exacte explicitement revue et
le protocole relationnel supporté par le candidat. Les changements
d'application mélangés à ce protocole sont refusés. Le filtre de chemins SQL ne
prouve pas l'absence de migration implicite : la revue reste obligatoire.
Une cible qui dépend d'un chemin de staging ou de fichiers locaux non
versionnés supplémentaires est refusée avant la révocation. Les transitions
non prises en charge gardent leur procédure dédiée. Aucun déploiement
automatique sur production ni changement de cron. PHP 8.4 et Python 3.13,
Composer 2, Git et curl sont requis. Une CI verte ne remplace pas la
recette privée ni les contrôles HTTP réels.

### Déploiement distant sans terminal : boîte aux lettres data-only

La voie normale pour une livraison déjà fusionnée peut être déclenchée sans
session SSH ni terminal sur le serveur. Le worker de déploiement installé sous
le compte `webmaster` observe toutes les deux minutes la branche privée de
commande `ops/production-deploy-request` du dépôt
`wikidebates/CrawlerBurstProtection`. Cette localisation est historique,
mais le protocole est volontairement **data-only** : la branche doit contenir
uniquement `deployment-request.json` et aucun code de cette branche n'est
exécuté.

Une requête `deploy` fixe exactement :

- les révisions Farm/Core réellement installées avant la livraison ;
- la révision Farm fusionnée visée et ses pins Core/Vector/Minerva ;
- la PR fusionnée, son head revu et son arbre Git exact ;
- l'attestation que les composants privés concernés ont été revus.

Le worker ne fait jamais confiance à cette attestation seule. Avant
l'exécution il relit GitHub et exige la branche `main` protégée, la PR
fusionnée exacte, l'arbre revu identique, le statut `deployment-ready`, les
CI publiques requises, les pins exacts, un checkout local propre, le
prédécesseur attendu, une charge admissible et l'absence de livraison déjà
en attente. Il exécute ensuite uniquement le lanceur approuvé
`maintenance/updateWikidebates.py` avec une cible SHA fixe. Les verrous,
préparations FR/EN, contrôles Composer, recertifications et validations HTTP
restent ceux du lanceur normal.

La publication de la requête peut être faite par un connecteur GitHub
autorisé, notamment depuis ChatGPT, avec mise à jour non forcée de l'unique
fichier et contrôle du SHA précédent de la branche. **Aucun accès terminal au
serveur n'est alors nécessaire.** La réussite n'est acquise qu'après
observation, par MCP, du même SHA de requête avec `succeeded/complete` et des
révisions installées correspondant à la cible. Une requête `running`,
`blocked` ou interrompue ne doit jamais être écrasée ou rejouée
automatiquement ; il faut diagnostiquer son reçu avant de publier une nouvelle
requête.

Pour les mises à jour correctives MediaWiki générées par
`auto-mediawiki/*`, utiliser la PR automatique fusionnée et son arbre exact.
Si les pins privés Core/Vector/Minerva ne changent pas, l'attestation de revue
porte sur cette identité inchangée. S'ils changent, leurs validations privées
doivent être revues avant publication de la requête. Cette boîte aux lettres
est la voie distante durable ; l'alias local ci-dessous reste seulement une
voie de secours opérateur.

### Alias Git local

Depuis la racine du checkout de production, une fois la nouvelle version du
programme installée :

```sh
git config --local alias.maj '!python3 maintenance/updateWikidebates.py --yes'
git maj
```

Cet alias signifie que lancer `git maj` constitue l'approbation opérateur de
la livraison fusionnée, y compris d'une recertification admise après revue
GitHub. Il ne rend pas les mises à jour automatiques, ne remplace ni la revue
GitHub ni la certification SQL, et ne permet aucune migration refusée.
`git maj --interactive` rétablit l'approbation historique si nécessaire.
Les options de lecture restent indépendantes (`git maj --check`,
`git maj --rehearse`, `git maj --verify-cron`). `UPDATE_TOTAL_SECONDS` mesure
la commande complète, y compris la prise des verrous.
Aucune nouvelle infrastructure cron ou modification des caches.
