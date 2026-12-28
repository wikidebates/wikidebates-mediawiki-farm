# Contrôle Git en lecture seule du déploiement Wikidébats

Ce contrôle sert à relever les **versions effectivement présentes dans un répertoire de déploiement**, sans les modifier. Il complète la [politique des branches](wikidebates-branch-policy.md).

## Utilisation

Sur **chacun des serveurs FR et EN**, identifier d'abord le répertoire MediaWiki réellement utilisé par le site, puis exécuter depuis ce répertoire :

```sh
bash maintenance/inspectFarmDeployment.sh
```

Le programme ne fait aucun `git fetch`, `git checkout`, `git submodule update`, appel HTTP, accès SQL, purge, ni opération sur cron. Il ne lit ni n'affiche les secrets de `LocalSettings.php`.

Il affiche la branche et le SHA du dépôt, la version MediaWiki déclarée, le nombre de fichiers suivis modifiés et le bilan des sous-modules présents par rapport aux **gitlinks** enregistrés dans le commit. Il vérifie aussi la présence de Flow, Interlanguage, PageForms et du fichier AutoParentLink dans le sous-module Wikidebates.

Code de sortie : `0` si l'arbre suivi et tous les sous-modules **nécessaires au wiki** sont cohérents ; `1` si une anomalie doit être examinée ; `2` si le répertoire n'est pas le bon dépôt Git. Une copie de CI sans sous-modules initialisés renverra normalement `1`.

**Exception explicite :** `extensions/CrawlerProtection/build` est le sous-module `gesinn-it-pub/docker-compose-ci`, requis par le **Makefile Docker des tests de CrawlerProtection**, mais **pas par son code PHP en production**. Une absence de ce dossier est affichée comme `OPTIONAL_UNINITIALIZED` et n'empêche pas un résultat `GIT CHECK OK` si tous les autres contrôles passent. Un mauvais SHA d'un sous-module *présent*, y compris celui-ci, reste toujours signalé comme `MISMATCH` et fait échouer le contrôle.

Ce relevé vérifie la cohérence avec **le commit déjà installé**, pas sa fraîcheur par rapport à `main` sur GitHub. Un `GIT CHECK OK` ne valide pas un éventuel déploiement en retard.

**Une concordance Git ne garantit pas à elle seule que ces fichiers sont ceux chargés par PHP-FPM ni que les modifications sont déployées.** Vérifier également le document root, les configurations réellement incluses, les éventuelles modifications locales hors Git, les services et les workers.

## Vérifications complémentaires, séparées du script

- Comparer le SHA relevé avec celui de la branche `main` sur GitHub et avec la version que l'on souhaite réellement déployer ; une différence ne doit jamais entraîner une mise à jour automatique.
- Vérifier les déclarations de chargement des extensions sur les deux wikis : conserver `VisualEditor`, `PageFormsWikidebates` et `Flow` ; ne laisser aucune déclaration de chargement de `VEForAll` ou `VEForAllMobileDeps`. Le code de VEForAll est fourni par PageFormsWikidebates.
- Contrôler manuellement `LocalSettings.php`, les jobs, les éventuels crons de préparation du cache et les versions de dépendances, sans afficher de secrets dans des tickets publics.
- **Ne pas lancer** `git clean`, `git reset --hard`, `git submodule update --force`, `composer update`, des jobs ou des purges sur la production à la suite de ce relevé sans plan de déploiement séparé.

## Profil natif FR/EN et retrait définitif de SMW

Semantic MediaWiki et Semantic Result Formats ne font plus partie du profil
de production (décision du propriétaire du 14 décembre 2026).
Ne pas les réinstaller, les recharger, réactiver leurs anciens jobs ou reprendre
leurs campagnes de validation de fraîcheur. Vérifier l'absence des dépendances
dans le verrou Composer actuel et les extensions chargées. Le contrôle
`tests/ci/checkSmwRetirementLock.php` et les tests natifs conservent les
garanties de non-régression ; les anciens verrous ne sont pas réinstallés.
Les procédures de restauration d'anciennes sauvegardes restent des archives
distinctes, non une instruction de migration ou de suppression en production.

Les relations parentes, les portails et les métadonnées utilisent désormais
le graphe SQL et les lecteurs natifs. Vérifier les certificats, les lecteurs
HTTP et la politique d'admission/conservation des caches conformément à
[Core #398](https://github.com/wikidebates/wikidebates-core/issues/398).
Une absence de certification ne doit pas être masquée par un repli SMW,
une purge générale, une nouvelle certification forcée ou une désactivation
des protections. La recherche sémantique E5 est indépendante de SMW.

Les tests d'intégration FR/EN utilisent MediaWiki 1.43 et PHP 8.4 sans SMW
ni SRF. Voir [le contrat CI natif](https://github.com/wikidebates/wikidebates-core/blob/main/docs/native-ci-after-smw.md).
Les preuves historiques restent dans Git et le ticket Core #61 est clos.

### Graph maintenance and deployment serialization

The existing exclusive lock also supports cooperating shared maintenance
commands: `python3 maintenance/withFarmDeploymentLock.py --shared -- COMMAND ...`.
Use exclusive mode for every operation that changes the deployed checkout or
private graph review files; the original `-- COMMAND` syntax remains exclusive.
An optional `--wait 10` waits up to ten seconds before returning 75 on
contention. Do not retry a deployment by bypassing the lock.

There is only one private Farm flock. A waiting exclusive request does not
block shared work until it actually holds that lock. The former admission
flock caused a production deadlock during Farm #1002: a displayed-title
campaign held a shared lock while waiting for a separate cache worker;
the waiting deployment prevented that worker from acquiring its own shared
lock. Never unlink the old admission inode during migration, even though
new callers no longer use it.

`updateWikidebates.py` waits up to 1800 seconds for exclusive acquisition
(the hourly cache envelope is 840 seconds); shared checks and preparation
retain their 60-second bound. Scheduled maintenance can still use wait 0
and its existing exit-75 skip handling. Direct legacy `flock` callers
still exclude deployment on the original inode. No FIFO or strict writer
priority is promised. Optional reviewed full cache reconstruction can yield
cooperatively to a pending deployment at safe boundaries (Core #521);
ordinary cache renewal and dependencies of admitted maintenance must remain
eligible until the actual exclusive lock is acquired.

The wrapper passes the real open lock descriptor and its mode to children.
A coordinated post-deployment maintenance command can validate and reuse the
inherited exclusive descriptor without dropping it or creating a second lock.
A standalone maintenance command takes a shared lock; multiple independent
campaigns still need their own database/campaign locks. The Farm lock file is never
unlinked. This lock does not authorize graph projections or certificates,
and cannot protect deployments that ignore it.


### Single private graph review source

After the first reviewed deployment handoff has been planned, the optional
`maintenance/WikidebatesGraphReviewSettings.php` helper lets LocalSettings
consume the *same* private per-wiki JSON path passed to the existing
`runArgumentGraphCampaign.py --fr-review/--en-review`. Do not duplicate the
descriptor in a PHP array. The deployment-specific private configuration
must select the correct language and path. For example, after that selection:

```php
require_once "$IP/maintenance/WikidebatesGraphReviewSettings.php";
$wgWikidebatesNativeGraphReadReview =
	WikidebatesGraphReviewSettings::load( $privateReviewPath, $language );
```

This is an opt-in one-time configuration migration, not an instruction to
enable the graph on a new wiki. Preserve the existing reader/pilot/writer
flags, permissions, and cache protections. The path must be canonical,
outside the Farm checkout, with a private 0700 parent and a single regular
0600 file owned by the PHP effective user (where POSIX is available).
Confirm both the cron and PHP-FPM can read it; do not broaden permissions
to work around a different worker identity. An inaccessible or malformed
file returns an invalid non-false review, which closes native SQL reads
and old cache admission. Core still validates the full descriptor and
database certificate. A successful load records only the SHA-256 of the
source path for the CLI preflight, not its contents or credentials.

The JSON is read on each configuration load, so a private atomic replacement
does not depend on PHP OPcache invalidating a second copied descriptor.
Do not update it in place. The Farm deployment lock and approved transition
journal remain mandatory for descriptor changes. This helper neither edits
LocalSettings nor writes any SQL state. Test on both languages before
replacing the existing configuration, and keep the original private
configuration for rollback.


## Deploiements compatibles avec le graphe SQL

Le 8 decembre 2026, la reprise des lecteurs FR/EN a etabli deux causes
distinctes des interruptions : les changements de runtime PHP invalident
l'approbation de maintenance ; les restrictions PHP-FPM `open_basedir`
peuvent rendre un fichier prive accessible au CLI mais pas aux lecteurs web.
Les descripteurs de production sont desormais dans le repertoire prive
`~/files/wikidebates-graph-reviews`, accessible aux deux SAPI, hors document
root. Ne pas assouplir les droits ni copier ces fichiers dans le depot.

Le cron court lance le mainteneur versionne chaque minute ; il renouvelle
des certificats de 300 secondes. Le succes de son installation n'atteste
pas son execution periodique : verifier les derniers rapports prives dans
`state/maintenance-runs` et les lecteurs HTTP.

### Parcours compatible, sans nouvelle approbation

`maintenance/deployCompatibleGraphRelease.py` est une commande opt-in
pour une livraison deja revue et validee par la CI et le coordinateur
GitHub. Elle ne choisit pas de nouvelle livraison et ne fait aucun fetch.
Apres avoir recupere les objets Git requis sans changer le checkout, on
peut examiner la cible locale :

```sh
python3 maintenance/deployCompatibleGraphRelease.py --target origin/main
```

Le script prend le verrou exclusif existant. Il verifie le fast-forward,
les gitlinks, les arbres reels et les collisions avec des fichiers locaux
(y compris ignores). Il accepte seulement des changements statiques
JS/CSS/LESS ordinaires sous modules/, de tests/documentation et les
fichiers d'orchestration explicitement listes. Les autres gitlinks, PHP,
manifestes, traductions et chemins inconnus necessitent une revue separee.
Les SHA identifient les arbres a deployer, pas une liste de versions
autorisant automatiquement le runtime.

Il observe ensuite, pour les deux wikis, les descripteurs de lecture
existants, l'installation SQL, le fichier source partage et l'empreinte
de compatibilite initialisee. Le mode par defaut ne change ni le checkout
ni la base, ni les certificats, ni le cron ; seuls des rapports prives
sont crees. Si la cible deja revue est compatible, appliquer explicitement
le meme SHA affiche :

```sh
python3 maintenance/deployCompatibleGraphRelease.py --target SHA_REVU \
	--apply-reviewed-compatible-release
```

La commande ne change que les fichiers suivis de cette livraison
fast-forward, avec le pin Core exact, puis recommence les deux preflights,
renouvelle les certificats via le mainteneur officiel et verifie les six
panneaux HTTP anonymes (contributions recentes, portails modifies et actifs).
Aucun descripteur n'est genere ou modifie. Les certificats existants
restent valides pendant une mise a jour purement statique ; en cas de
derive inattendue apres checkout, le script tente la revocation exacte
par le mainteneur. Aucun rollback Git force, purge, changement de config
ou de cron. Un echec HTTP n'est pas une validation du deploiement : garder
les logs prives, verifier le serveur ; le cron ne peut renouveler que le
runtime deja approuve. Seul `DEPLOYMENT=COMPLETE` atteste les controles de
cette commande, pas les requetes futures.

### Transition entre deux runtimes independamment approuves

Le meme outil peut orchestrer un changement PHP du Core, si les deux
descripteurs cibles ont ete independamment revus avant le deploiement.
L'approbation n'est jamais construite a partir du seul runtime observe.
Le coordinateur GitHub et la CI doivent avoir valide la livraison exacte ;
le manifeste local lie cette livraison aux descripteurs approuves par
l'operateur. Ce fichier prive n'est pas une signature ni un substitut a
la revue.

Conditions prealables :

- Le lanceur Core doit deja supporter le protocole de hold de Core #390.
  Le lanceur et le verrou doivent etre identiques aux deux extremites.
  Le premier deploiement de ce protocole est une operation distincte.
- Objets Git disponibles localement, cible exacte, fast-forward et pin
  Core correspondant. Pas de changement d'autre sous-module, de
  dependances Composer, de schema SQL, de configuration ni de permissions
  de fichiers. Ces operations gardent leur procedure specifique.
- Dans un nouveau repertoire prive canonique 0700, preparer
  `release.json`, `fr-review.json` et `en-review.json` (0600).
  Les descripteurs cibles sont distincts des fichiers actifs et valides
  pour la campagne existante ; ne jamais les copier dans Git.

Le manifeste comporte exactement les champs suivants :

```json
{
	"version": 1,
	"from": {"farm": "SHA_FERME_ACTUEL", "core": "SHA_CORE_ACTUEL"},
	"to": {"farm": "SHA_FERME_CIBLE", "core": "SHA_CORE_CIBLE"},
	"old": {"fr": "DIGEST_REVUE_FR_ACTUELLE", "en": "DIGEST_REVUE_EN_ACTUELLE"},
	"next": {"fr": "DIGEST_REVUE_FR_CIBLE", "en": "DIGEST_REVUE_EN_CIBLE"}
}
```

Pour la transition unique depuis un profil obsolete ou non reproductible
(par exemple les anciens identifiants d'objets PHP des closures), une
approbation independante peut explicitement utiliser `"version": 2` et
ajouter `"predecessor": "revocation-only"` au manifeste. Ce mode n'est
jamais choisi automatiquement apres un echec. Il conserve les controles
de base, schema, capture et source de revue partagee du predecesseur,
mais n'exige pas de renouveler son ancien runtime. Le hold durable est
ecrit avant la revocation exacte. Apres le fast-forward, le lanceur Core
doit constater les deux bases non scellees et la compatibilite exacte
des deux descripteurs cibles independamment approuves avant son
`--bootstrap-review-handoff`. Un arret avant cette creation d'intention
est reprenable avec le meme manifeste et les deux anciens descripteurs ;
une selection interrompue reutilise l'intention native existante.
Aucun descripteur n'est genere et aucun controle du runtime cible n'est
assoupli. Utiliser le format v1 pour les transitions ordinaires.

Les SHA Git ont 40 caracteres hexadecimaux. Les digests des objets
JSON sont calcules sur la serialisation ASCII canonique
`json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`
avec SHA-256 (64 caracteres hexadecimaux, sans saut de ligne). Les valeurs
ci-dessus sont seulement des exemples de champs, pas un manifeste valide.

Preflight seul :

```sh
python3 maintenance/deployCompatibleGraphRelease.py \
	--target SHA_FERME_CIBLE --review-plan /chemin/prive/release.json
```

Apres revue du preflight, ajouter `--apply-reviewed-compatible-release`
pour executer exactement ce plan. Le SHA doit etre fixe : `origin/main`
est reserve a l'inspection statique.

Sous le verrou exclusif, le script cree un etat prive de progression et
un hold durable ; le cron ordinaire ne peut plus renouveler de certificat
pendant la transition. Le lanceur officiel enregistre la transition,
revoque les anciens certificats, puis le script effectue le fast-forward.
Il verifie le runtime installe, selectionne seulement les descripteurs
approuves, renouvelle les certificats et controle les six reponses HTTP.
Une seconde tentative HTTP avec le meme contrat est possible en cas
d'edition concurrente. Le hold n'est libere qu'apres la completion native
et l'enregistrement durable du recu.

En cas d'interruption, conserver le manifeste, les descripteurs cibles,
le hold et les journaux prives. Reexecuter exactement la meme commande
pour reprendre l'etape enregistree (y compris apres une mise a jour de la
Ferme interrompue avant le checkout Core). Un echec tente une revocation
exacte des certificats ; le hold reste actif et les certificats de duree
bornee expirent si cette revocation est impossible. Il n'y a pas de
retour arriere automatique, ni de suppression du hold par delai.
Un recu termine peut etre reverifie sans recréer la transition.
Ne jamais effacer manuellement le hold ou le journal pour contourner
une erreur. Les deploiements et commandes SQL qui ignorent ces verrous
restent hors de cette protection.


### Observation d'une cible avant approbation et preuve du cron

Le nouvel outil `maintenance/inspectGraphRelease.py` observe un Core
fusionne, identifie par le gitlink d'un SHA Ferme deja recupere depuis
`origin/main`. Il prend le verrou partage de deploiement, exige un
checkout coherent et des descripteurs actifs inchanges, extrait le Core
dans un repertoire prive temporaire, et verifie chaque fichier contre
son objet Git exact. Le manifeste cible est charge dans deux processus
CLI independants par wiki, via le wrapper de configuration existant.
Aucun fichier de production, descripteur, certificat ou index n'est
modifie. Le fichier prive `observations.json` et les logs contiennent
les observations (non approuvees) et le delta de chemins Git.

```sh
python3 maintenance/inspectGraphRelease.py --target SHA_FERME_FUSIONNE
```

Le mode cible n'accepte que les changements Core ordinaires et les
changements Ferme explicitement reconnus par le parcours compatible,
pas d'autre gitlink, configuration, migration SQL ou Composer. Un hook
defini dans le Core lui-meme peut avoir une identite sensible au chemin
de staging ; ne pas assimiler cette observation au runtime installe
sans verifier ce point. Les quatre closures LocalSettings observees
en production gardent leur emplacement. Le deploiement recontrole
toujours les digests approuves avec le vrai checkout. Une observation,
meme stable et associee a une CI verte, ne genere aucune approbation.

Apres une transition acceptee, sans conserver le verrou ni lancer
manuellement une maintenance pendant le controle :

```sh
python3 maintenance/inspectGraphRelease.py --verify-cron
```

Le controle verifie un unique runner prive de minute, son contenu et
son entree cron inchanges, les descripteurs et la livraison inchanges,
trois nouvelles executions ordinaires FR/EN completes, les delais de
renouvellement croissants et un certificat encore frais. Il ne lance
lui-meme aucune maintenance. L'operateur doit exclure les invocations
manuelles simultanees : les rapports du lanceur n'attestent pas a eux
seuls l'identite du processus parent.
Le controle prend aussi le verrou prive `journal-wakeup-exclusion.lock`
pendant toute la fenetre de preuve : le surveillant compatible ne peut pas
lancer de maintenance anticipee. Le cron ordinaire ne prend pas ce verrou
et continue normalement. Si un reveil est deja en cours, le controle
retourne `CRON=OPTIONAL_WAKEUP_BUSY` sans produire de preuve ; recommencer
apres sa fin. Le verrou ne remplace ni le verrou du lanceur ni celui du
deploiement. Ne pas supprimer ce fichier, meme entre deux executions. Un resultat insuffisant doit etre
diagnostique, jamais remplace par un renouvellement manuel presente
comme une preuve cron.


### Adoption unique du lanceur et inventaire post-retrait

Si l'ancienne livraison de production precede Core #390 / Ferme #591,
`inspectGraphRelease.py --adopt-hold` installe uniquement cette livraison
CLI deja revue, sous le verrou exclusif. Les deux blobs exacts du lanceur
sont verifies, ainsi que l'ascendance et les seuls changements permis
(lanceur, son test et sa documentation, gitlink Core). Aucun nouveau
certificat, descripteur, code PHP, cache ou index n'est modifie. La reprise
d'un checkout interrompu entre Farm et Core est bornee a ce gitlink ; les
autres composants restent controles. Si le nouveau lanceur est deja
installe dans un descendant coherent, aucune operation n'est necessaire.
Ne pas revenir a un ancien commit ni essayer de renouveler un ancien
profil non reproductible pour cette adoption.


### Migration ponctuelle du lanceur Core #557

Le lanceur Python de Core #557 introduit le chemin de maintenance ordinaire
independant du runtime. Le protocole de handoff sous hold demeure inchange.
L'ancien updater refuse cette modification de lanceur. La nouvelle version
admet uniquement la paire exacte de pins Core et de blobs deja revue pour
cette migration, avec une cible Farm explicite et une rehearsal ou une
approbation explicite. Toute autre modification de lanceur reste refusee.
Ce controle appartient a la livraison, pas a la validite des relations du graphe.

Pour adopter l'updater, utiliser son runner complet (les cinq fichiers
`RUNNER_FILES`) extrait dans un repertoire prive depuis le commit Farm
fusionne et valide, sans ecrire dans le checkout actif. Verifier chaque blob
contre ce commit. Executer d'abord ce runner avec `--rehearse --target SHA_FARM`
et traiter tout refus avant la mise en ligne. Apres validation de cette cible,
utiliser le meme runner avec `--yes --target SHA_FARM`. Le verrou, les
controles des deux wikis, la preparation privee, le hold et le journal natifs
restent ceux du parcours habituel; aucune exception de schema, LocalSettings,
permissions ou reconstruction du graphe n'est introduite. Cette adoption ne
rend pas admissible une autre version du lanceur.

`inspectGraphRelease.py --audit-retirement` effectue un inventaire
strictement en lecture seule sur les six wikis : extensions chargees,
tables SMW/SRF/SESP/Maps, jobs SQL historiques et deuxieme categorie
`wd_smw_*` (anciens caches propres a Wikidebates, non couverts par
les 85 tables SQLStore retirees). Le controle signale aussi des chemins
de dossiers historiques. Il ne supprime rien. Une table de cache
residuelle doit faire l'objet d'une revue et d'une sauvegarde distinctes ;
ne pas appliquer le retrait SQLStore a des noms arbitraires. Les files
de jobs externes et la configuration privee restent a verifier.
