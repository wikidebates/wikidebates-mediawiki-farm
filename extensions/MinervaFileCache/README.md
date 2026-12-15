# MinervaFileCache

Extension autonome pour **MediaWiki 1.43.x**, **MobileFrontend 2.4.x** et
**MinervaNeue**. Elle conserve le HTML complet des pages mobiles dans un stockage
distinct du cache desktop. Elle ne dépend d'aucune extension propre à un wiki, ne change pas le
contenu à lire et ne demande aucune modification du code de MediaWiki ou de
MobileFrontend.

Dès que l'extension est chargée et que son répertoire de cache est utilisable,
**toutes les pages mobiles éligibles sont couvertes**. Il n'y a ni liste de
pages, ni paramètre de test à ajouter aux URL. Le cache est activé par défaut ;
un répertoire absent ou inutilisable laisse MediaWiki afficher les pages normalement.

## Installation et activation

1. Copier **ce dossier complet**, avec son `extension.json`, dans
   `extensions/MinervaFileCache` de chaque installation MediaWiki. Ne copier
   que cette extension : aucune autre extension spécifique à un site n'est
   nécessaire.

2. Créer un répertoire **hors de la racine web**, accessible en écriture par le
   processus PHP. Adapter `www-data` à l'utilisateur réel de PHP-FPM :

   ```sh
   sudo install -d -m 0700 -o www-data -g www-data /var/cache/mediawiki/minerva
   ```

3. Après le chargement existant de MinervaNeue et MobileFrontend, ajouter dans
   `LocalSettings.php` :

   ```php
   wfLoadExtension( 'MinervaFileCache' );

   // Conserver le répertoire et les réglages du cache desktop déjà en place.
   $wgUseFileCache = true;

   $wgMinervaFileCacheDirectory = '/var/cache/mediawiki/minerva';
   ```

   `$wgUseFileCache` doit être actif : MediaWiki appelle le point d'intégration
   des vues à cette condition. Ne pas déplacer le cache desktop vers le nouveau
   répertoire. Aucun `update.php`, changement de base ou préchauffage n'est requis.
   Les fichiers mobiles sont créés à la première visite éligible. Il n'est pas
   nécessaire de définir `$wgMinervaFileCacheEnabled` : sa valeur par défaut
   est `true`. Sans répertoire valide, la classe d'affichage habituelle de
   MediaWiki est conservée. Le chemin doit aussi être autorisé par `open_basedir`
   si PHP-FPM applique cette restriction.

Les wikis français et anglais peuvent utiliser le même répertoire si le même
processus PHP y accède : le stockage est séparé par identifiant de wiki. Sur
plusieurs serveurs PHP, utiliser un système de fichiers partagé qui prend en
charge `flock` et le renommage atomique ; des disques locaux indépendants ne
reçoivent pas tous les invalidations.

## Vérifier le fonctionnement

Faire deux GET identiques sur une page publique, avec un User-Agent mobile, sans
connexion et sans cookies. Ne pas utiliser `curl -I`, qui envoie une requête HEAD.

```sh
curl -sS --compressed -D - -o /dev/null \
  -A 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36' \
  'https://wiki.example.org/wiki/Titre_de_la_page'
```

Répéter exactement la commande. L'en-tête `X-Minerva-File-Cache` doit indiquer
`MISS`, puis `HIT`. `X-Minerva-File-Cache-Age` donne l'âge d'un hit en secondes.
Une visite à l'ordinateur continue d'utiliser le cache desktop habituel.
La requête doit atteindre MediaWiki : une page de challenge Cloudflare ou une
réponse déjà conservée par un intermédiaire ne prouve rien sur ce cache.

`BYPASS; reason=…` signifie que le rendu habituel a été conservé :

| Motif | Signification |
| --- | --- |
| `cookie` / `session` | Cookies présents, visiteur connecté ou session persistante |
| `query` / `request-headers` | Variante de lecture, requête AJAX, plage ou demande sans cache |
| `variant` / `page` | Langue/skin différent, redirection ou notification personnelle |
| `extension-veto` | Refus d'une extension, ou intégration MobileFrontend non reconnue |
| `nonce` / `csp-nonce` | Réponse avec nonce ; elle ne sera pas partagée entre visiteurs |
| `parser-expiry` | Sortie d'analyse sans expiration cache valide (par exemple avec `__NOCACHE__`) |
| `not-public` / `redirect` / `http-status` / `headers-sent` | Réponse non publique, redirection, statut différent de 200 ou en-têtes déjà envoyés |
| `cache-control` / `response` | Réponse non conservable, personnalisée ou autre qu'un succès HTML |
| `header-…` / `vary` | En-tête ou source de variation non pris en charge |
| `storage-error` | Répertoire ou stockage indisponible ; détails dans le canal de log `MinervaFileCache` |
| `busy` / `not-stored` | Remplissage concurrent, invalidation pendant le rendu ou réponse trop volumineuse |

Sans en-tête, vérifier le chargement dans `Special:Version`, la configuration
d'un répertoire de cache privé accessible, `$wgUseFileCache`, le véritable
affichage mobile et les éventuelles extensions qui fournissent leur propre
classe `Article`. Si le stockage est indisponible dès la création de l'article,
l'extension ne remplace pas sa classe et n'ajoute aucun en-tête de diagnostic. Désactiver les diagnostics en
mettant `$wgMinervaFileCacheDebugHeaders = false` si souhaité.

## Périmètre et conservation

- GET de la vue courante en Minerva, visiteur anonyme sans cookies, langue du
  contenu et permissions de lecture vérifiées **avant** de servir le fichier.
- Toutes les pages normales, y compris discussions, catégories et descriptions
  de fichiers. Les classes natives `CategoryPage` et `ImagePage` sont conservées.
- Sessions connectées, cookies, notifications personnelles, redirections,
  anciennes révisions, formulaires, actions API et pages spéciales exclus.
- Par défaut, un fichier distinct par URL, User-Agent complet, langue acceptée et variante
  de sous-domaine. Avec `$wgMinervaFileCacheSharedMobileProfile = true`, le contexte
  mobile standard anonyme utilise une clé commune aux navigateurs de téléphone,
  sans distinction Android/iPhone. La langue effective doit être celle du wiki ;
  tablettes, vues non mobiles, AMC/bêta et contextes non compatibles restent hors
  de ce profil. Les anciennes clés ne sont pas migrées. Ce mode est explicite :
  vérifier les extensions et personnalisations susceptibles de varier le rendu
  selon le navigateur avant activation. La politique de sécurité reste inchangée.
- Le HTML et les en-têtes de sécurité compatibles sont restitués ensemble.
  Aucune politique CSP n'est affaiblie : les réponses à nonce sont exclues.
  Les réponses qui posent un cookie ou déclarent un `Vary` inconnu sont exclues.
- Les réponses conservées portent `Cache-Control: private, no-store, max-age=0`.
  Le cache se trouve sur le serveur PHP ; aucun cache partagé en amont n'est
  nécessaire. Cloudflare et le serveur web doivent respecter ces en-têtes.
- Les fichiers sont compressés sur disque. La compression HTTP reste gérée par
  MediaWiki, PHP ou le serveur web, avec les réglages existants.

**Par défaut, les fichiers ne sont soumis à aucune expiration temporelle.**
Le HTML est conservé jusqu'à la modification de sa page, une purge explicite,
un changement d'identité de cache ou un événement de sécurité. Un changement
des résultats de recherches SMW sur une autre page ne déclenche pas de purge
dans l'extension Wikidebates. Les droits de lecture et les règles de
publication anonyme restent vérifiés.

Les paramètres facultatifs sont :

```php
$wgMinervaFileCacheTTL = 604800; // FACULTATIF : sept jours si souhaités (défaut = 0, illimité).
$wgMinervaFileCacheMaxBytes = 4194304; // Taille maximale du HTML par fichier.
$wgMinervaFileCacheDebugHeaders = true;
$wgMinervaFileCacheEpoch = '1';
```

Changer `MinervaFileCacheEpoch` à chaque déploiement qui modifie le HTML PHP,
l'habillage ou des réglages de rendu. Cela invalide les anciennes entrées
immédiatement. Une purge de la page ou une édition ordinaire ne nécessite pas
de changer ce réglage.

## Invalidations et visibilité des fichiers existants

MediaWiki déclenche une purge HTML lors des suppressions et des
modifications de visibilité des révisions. L'extension continue d'invalider
ses variantes via `TitleSquidURLs` et écoute aussi
`ArticleRevisionVisibilitySet` pour supprimer explicitement
la génération mobile après un masquage de révision.

Une purge peut cependant être différée ou échouer. **Avant un HIT**,
MinervaFileCache vérifie donc sur la **base primaire** que le titre demandé
désigne encore la même révision et le même `page_touched`, que
`rev_deleted` est nul (contenu *et* métadonnées visibles),
et que la lecture anonyme reste autorisée. La même vérification est
répétée avant et après publication d'un nouveau fichier. Une
révision masquée ne peut pas réutiliser un ancien HTML simplement
parce que son numéro de révision n'a pas changé. Une protection de
type « édition réservée aux administrateurs » ne retire pas à elle
seule le droit de lecture publique.

Ce contrôle impose une consultation de la base primaire sur les
vues mobiles éligibles : c'est un choix explicite de confidentialité
contre une partie du gain de latence des HIT. Une panne de la base
empêche la validation du fichier et fait revenir au rendu MediaWiki
normal ; elle ne doit pas autoriser l'utilisation du HTML stocké.

Les tests couvrent les refus de lecture avec un fichier encore
présent, la suppression, le déplacement et la purge postcommit
simulée de RevisionDelete, ainsi que les différents bits de
`rev_deleted` en tests unitaires. Les changements
d'autorisation pendant une réponse déjà en cours restent soumis
aux garanties ordinaires de MediaWiki ; les vérifications ne
remplacent pas la protection des accès au niveau du serveur web
ou du CDN.

## Préchauffage des pages

La commande de maintenance `prewarm` visite les pages avec de **vraies requêtes
HTTP GET mobiles anonymes**, sans cookies. Elle ne remplit pas directement
les fichiers depuis le parseur : elle respecte donc les règles d'éligibilité,
de sécurité et de variation de MinervaFileCache.

Depuis la racine MediaWiki :

```sh
# Premier test limité à 20 pages, avec point de reprise.
php maintenance/run.php MinervaFileCache:prewarm --limit=20 --resume

# Continuer ensuite sur toutes les pages restantes.
php maintenance/run.php MinervaFileCache:prewarm --resume
```

Dans une ferme de wikis, ajouter `--wiki=IDENTIFIANT` à chaque commande,
puis recommencer pour chacun des wikis concernés.

Par défaut, toutes les pages non redirigées, de **tous les espaces de noms**
enregistrées dans la table `page` sont parcourues par lots de 100.
Certaines réponses restent exclues par la politique du cache (`BYPASS`).
Les pages protégées en lecture ne deviennent jamais publiques.

Les espaces sémantiques **Attribut/Property** et **Concept** utilisent dans SMW
7.3 des classes d'article personnalisées via `ArticleFromTitle`. Elles ne
peuvent donc pas installer l'adaptateur MinervaFileCache. Le préchauffage
reconnaît exclusivement les identifiants de namespace `SMW_NS_PROPERTY` et
`SMW_NS_CONCEPT` et signale `SKIPPED_SMW_ARTICLE` **sans GET HTTP et sans
fichier cache**. Il ne transforme jamais les `NO_HEADER` inattendus en
succès. Les pages Projet, Catégorie, Fichier et les autres espaces compatibles
restent admissibles au préchauffage normal.

Les pages de discussion Flow dont le modèle de contenu est exactement
`flow-board` sont dynamiques : leur gestionnaire de contenu impose une
expiration de rendu à zéro. Le préchauffage signale donc
`SKIPPED_FLOW_BOARD` sans émettre de GET anonyme et sans créer de fichier
Minerva. Cette exclusion s'applique au modèle de contenu, **pas à tout
l'espace Discussion** : les pages de discussion classiques en `wikitext`
restent éligibles. Les réponses inconnues `NO_HEADER` conservent leur
comportement d'arrêt sécurisé.

### Préchauffer une page précise

La préparation coordonnée peut maintenant cibler un identifiant `page_id` au lieu
de parcourir toute la table `page` :

```sh
php maintenance/run.php MinervaFileCache:prewarm --wiki=fr --page-id=1220 --delay-ms=250
php maintenance/run.php MinervaFileCache:prewarm --wiki=en --page-id=1220 --dry-run
```

Ces commandes sont des exemples : le même identifiant peut désigner des
pages différentes sur les deux wikis. La commande fait au maximum un GET
anonyme vers la page ciblée ; elle ignore les redirections et les pages absentes,
et conserve les contrôles HTTP, de confidentialité, de réponse et de débit
existants. Les options de reprise et de filtrage par catégorie/espace de noms
ne sont pas cumulables avec `--page-id`.

En mode ciblé hors prévisualisation, une redirection réellement constatée
sur PRIMARY donne `Completed 1 pages; {"BYPASS":1,"bypassReasons":{"redirect":1}}`
sans requête HTTP ni publication de cache. Le coordinateur reconnaît déjà
cette exclusion et conserve ses contrôles de révision et de génération avant
l'acquittement. Une page absente reste `Completed 0 pages` (non acquittable).
Les parcours globaux et les prévisualisations excluent toujours les redirections.

Pour une préparation quotidienne sélective, ajouter `--skip-valid` à un
appel `--page-id`. La commande compare l'identité de la page sur la base
primaire et la **clé exacte** de la variante mobile (URL relative, protocole,
hôte, langue, User-Agent et en-têtes). Si un fichier valide est déjà présent,
elle renvoie `LOCAL_HIT` sans HTTP, sans parsing et sans réécriture. Un fichier
manquant, invalide ou appartenant à une autre variante est préparé par le GET
habituel. L'option est réservée au mode ciblé `--page-id` : le parcours global
reste inchangé. Le mode de préchauffage quotidien ne doit choisir qu'un petit
nombre de User-Agents explicitement utiles.

```sh
php maintenance/run.php MinervaFileCache:prewarm --wiki=fr --page-id=1220 --skip-valid --device=android
```

L'exécution ne supprime ni n'invalide les fichiers existants, et n'a pas à
préparer tous les autres articles. La planification d'un lot de pages éditées
relèvera du futur coordinateur.

### Préchauffer une catégorie

La commande peut également traiter **uniquement les pages membres d'une
catégorie** MediaWiki. Le nom est accepté avec ou sans préfixe `Category:`
(ou son équivalent localisé) :

```sh
# Pages directement membres de la catégorie (simulation).
php maintenance/run.php MinervaFileCache:prewarm --category="Articles" --dry-run --limit=20

# Membres de la catégorie et de toutes ses sous-catégories.
php maintenance/run.php MinervaFileCache:prewarm \
	--category="Articles" --recursive --limit=20 --resume

# Reprendre ce même préchauffage après le premier lot.
php maintenance/run.php MinervaFileCache:prewarm \
	--category="Articles" --recursive --resume
```

Sur une ferme, ajouter `--wiki=IDENTIFIANT`. L'option `--recursive`
est interdite sans `--category`. Elle descend dans l'arborescence à
tous les niveaux, sans boucle ni double visite lorsqu'une page appartient
à plusieurs catégories. `--namespace` peut limiter les membres aux pages
d'un espace de noms. La sélection comprend les pages de sous-catégories
elles-mêmes si elles sont des membres éligibles et que leur espace de noms
n'est pas exclu.

Les catégories peuvent exister sans page `Category:` : les liens
`categorylinks` suffisent à déterminer leurs membres. Une catégorie sans
membre produit simplement zéro page. Le point de reprise est distinct pour
chaque catégorie et pour les modes direct/récursif. Si les appartenances
changent pendant un parcours interrompu, utiliser `--reset --resume` pour
reprendre depuis le début et inclure les nouvelles pages anciennes.

Le délai par défaut de 6 secondes évite qu'un préchauffage continu non exempté
dépasse, à lui seul, la limite individuelle courante de CrawlerBurstProtection
(80 consultations anonymes par 300 secondes). D'autres requêtes partageant
la même adresse IP peuvent néanmoins déclencher une limitation. Un HTTP 429
interrompt le parcours ; si le serveur fournit un délai `Retry-After` en
secondes, celui-ci figure dans le message d'arrêt. Attendre la fin du
blocage avant de reprendre avec `--after-id` ou `--resume`.

Le préchauffage ne remplace pas les invalidations ni les contrôles habituels
de MinervaFileCache. Les très grandes arborescences peuvent occasionner des
requêtes de base de données coûteuses : commencer par `--limit=20`.

Options principales :

- `--limit=N` : s'arrêter après N pages ; 0 = aucune limite (défaut).
- `--delay-ms=N` : délai entre deux requêtes (6000 ms par défaut, minimum 250).
- `--pace-before-http` : option destinée au coordinateur, avec `--page-id --skip-valid`, hors prévisualisation et sans retries. Le délai complet est appliqué seulement si la variante locale est absente ou refusée et qu'un GET va être effectué. Une nouvelle lecture PRIMARY vérifie l'identité de la page après l'attente. Un `LOCAL_HIT` n'attend pas. Les appels sans cette option restent inchangés. Le coordinateur doit vérifier la capacité `TargetedHttpPacing::VERSION === 1` avant de l'utiliser ; aucun changement automatique de cadence ni de profil.
- `--timeout=N` : délai maximal HTTP en secondes (30 par défaut).
- `--retries=N` : jusqu'à N tentatives supplémentaires (0 à 3, **0 par défaut**) uniquement pour les erreurs transitoires `HTTP_429`, `HTTP_500`, `HTTP_502`, `HTTP_503`, `HTTP_504` et les erreurs réseau. Respecte `Retry-After` (secondes ou date HTTP) jusqu'à 120 secondes ; au-delà, s'arrête pour permettre une reprise manuelle sans insister prématurément.
- `--device=android|iphone` : User-Agent à préchauffer (Android par défaut).
- `--namespace=N` : ne parcourir qu'un espace de noms numérique.
- `--category="Nom"` : ne parcourir que les membres directs de cette catégorie.
- `--recursive` : inclure tous les niveaux de sous-catégories (nécessite `--category`).
- `--dry-run` : afficher les URL sans envoyer de requêtes.
- `--resume` : sauvegarder un point de reprise privé après chaque page dans
  le répertoire de cache, et continuer automatiquement au prochain lancement.
  Le point de reprise disparaît lorsque tout le wiki a été parcouru.
- `--reset --resume` : repartir de la première page ; chaque combinaison
  wiki/domaine/langue/appareil/namespace possède son propre point de reprise.
- `--after-id=N` : reprendre manuellement après l'identifiant SQL `page_id`
  N, sans `--resume`.

La commande nécessite `$wgUseFileCache = true`, un stockage accessible et
`$wgMinervaFileCacheDebugHeaders = true` pour confirmer `MISS` et `HIT`.
Elle utilise le domaine de `$wgServer` et ne suit pas les redirections.
Elle signale le statut HTTP réel (par exemple `HTTP_403`, `HTTP_429` ou
`HTTP_503`) et distingue `TRANSPORT_ERROR` des réponses HTTP. Les réponses
`HTTP_404` et `HTTP_410` n'interrompent pas le parcours.
Elle s'arrête sur les autres erreurs HTTP, les erreurs réseau, les erreurs de
stockage ou plusieurs réponses successives sans en-tête de diagnostic pour
éviter de surcharger PHP-FPM et Cloudflare. En cas d'interruption, relancer
la commande avec `--resume` ou reprendre après le dernier `page_id` affiché.

Pour un préchauffage soumis ponctuellement aux limites HTTP, préférer un
nombre réduit de nouvelles tentatives (par exemple
`php maintenance/run.php MinervaFileCache:prewarm --wiki=fr --resume --retries=1`).
Les refus permanents (notamment 403) ne sont jamais réessayés automatiquement.
Si l'en-tête `Retry-After` impose plus de deux minutes d'attente, le préchauffage
s'arrête et conserve son point de reprise.


**Attention :** le cache est indexé par User-Agent complet, URL et langue
acceptée. Un préchauffage Android ne remplit pas toutes les variantes Safari
iPhone ou toutes les versions de Chrome. Il est donc surtout utile pour les
variantes réellement consultées et peut produire beaucoup de fichiers.

## Pages froides et répertoires vides

Sur une page jamais stockée, MinervaFileCache vérifie désormais l'absence de
génération **sans créer de répertoire ni de verrou**. Si le HTML final est
non cacheable, aucun fichier n'est créé pour cette simple consultation.
Lorsqu'il est cacheable, la première publication crée la génération sous
verrou exclusif ; une purge intervenue pendant le rendu empêche cette
publication, de la même manière que pour un cache déjà initialisé.

Cette optimisation ne supprime pas les répertoires historiques. Les purges
et invalidations créent encore un marqueur de génération pour empêcher la
publication d'un rendu commencé avant leur exécution. Ne pas supprimer
automatiquement les répertoires contenant des fichiers `page.lock` ou
`fill.lock` pendant que PHP-FPM ou des jobs utilisent le stockage :
supprimer un verrou ouvert introduirait une course d'invalidation.

Le nombre de répertoires sans fichiers `.cache` ne suffit donc pas à
déterminer la source des créations (anciennes lectures, purges ou fichiers
expirés). Le meilleur indicateur d'efficacité reste l'observation des
`HIT`, `MISS` et `BYPASS` sur de vrais accès, complétée par les
statistiques et audits ci-dessous.

## Diagnostic du stockage

Avant d'envisager un regroupement des navigateurs et langues, mesurer la
fragmentation réelle du stockage par wiki :

```sh
php maintenance/run.php MinervaFileCache:stats --wiki=fr
php maintenance/run.php MinervaFileCache:stats --wiki=en
```

La commande renvoie le nombre de répertoires de pages (`pages`), le nombre
de fichiers de contenu (`files`), leur taille compressée totale en octets
(`bytes`) et le maximum de variantes dans un répertoire de page
(`maxVariantsPerPage`), les pages ayant plusieurs variantes
(`pagesWithMultipleVariants`) et leur répartition (`variantDistribution`).
Elle ne décompresse pas le contenu et ne modifie aucune entrée. Elle parcourt toutefois les fichiers : à exécuter en maintenance,
pas à chaque requête web. Ces chiffres ne sont pas des taux de HIT/MISS.

Pour mesurer si certaines variantes déjà stockées ont produit le même HTML et
les mêmes en-têtes, lancer un audit *en lecture seule*, limité en volume :

```sh
php maintenance/run.php MinervaFileCache:variants --wiki=fr --limit-pages=100 --max-variants=20
php maintenance/run.php MinervaFileCache:variants --wiki=en --limit-pages=100 --max-variants=20
```

Pour un wiki ayant environ 28 000 répertoires et jusqu'à 206 variantes
par page, les bornes explicites peuvent être augmentées en maintenance
(jusqu'à 50 000 répertoires et 250 variantes par page) :

```sh
php maintenance/run.php MinervaFileCache:variants --wiki=fr --limit-pages=30000 --max-variants=250
```

Cela parcourt davantage de répertoires et décompresse davantage de réponses :
choisir un créneau de faible charge si le serveur est sollicité.

`scannedPages` indique le nombre de répertoires visités,
`pagesWithMultipleFiles` ceux contenant plusieurs fichiers,
`validEntries` les entrées non expirées, décodées et contrôlées,
`identicalExtraEntries` le nombre de fichiers supplémentaires strictement
identiques (même identité, mêmes en-têtes et mêmes octets HTML) et
`divergentPages` les pages ayant au moins deux empreintes complètes différentes.

Pour interpréter ces différences, l'audit sépare maintenant leurs causes :

- `comparablePages` : pages possédant au moins deux entrées avec **la même
  identité** (révision, date de modification, époques de cache et format).
- `pagesWithIdentityDifferences` : pages avec plusieurs identités d'entrées ;
  ces identités ne sont jamais comparées entre elles pour conclure sur le HTML.
- `pagesWithHtmlDifferences` et `pagesWithHeaderDifferences` : pages où
  respectivement les octets HTML ou les en-têtes diffèrent **pour une même
  identité**. Une page peut apparaître dans les deux compteurs.
- `sameIdentityHtmlDuplicates` et `sameIdentityHeaderDuplicates` :
  fichiers supplémentaires avec respectivement un HTML ou des en-têtes
  identiques au sein de chaque groupe de même identité. Ces totaux ne
  prouvent pas à eux seuls que les réponses complètes sont interchangeables.

Les compteurs supplémentaires `volatileMetadataEntries`,
`volatileComparablePages`, `pagesWithOnlyVolatileHtmlDifferences`,
`pagesWithResidualHtmlDifferences` et
`sameIdentityHtmlDuplicatesIgnoringVolatile` servent à vérifier l'hypothèse
selon laquelle deux champs JavaScript propres à la requête, `wgRequestId`
et `wgBackendResponseTime`, expliquent les différences HTML. L'audit
remplace **uniquement en mémoire, pour ses empreintes**, ces deux valeurs
dans les blocs `<script>` où chacune apparaît exactement une fois. Les
groupes comparés doivent avoir la même identité de cache et tous leurs
fichiers doivent contenir ces deux champs exactement une fois.

`pagesWithOnlyVolatileHtmlDifferences` compte les pages dont au moins un
groupe d'identité diffère en HTML brut mais devient identique après cette
neutralisation, sans différence résiduelle dans les groupes comparables ;
`pagesWithResidualHtmlDifferences` compte les pages dont au moins un
groupe présente encore des différences après neutralisation.
`sameIdentityHtmlDuplicatesIgnoringVolatile` compte les fichiers HTML
supplémentaires identiques à l'intérieur de ces groupes après
neutralisation. Les pages avec champs absents, multiples ou non reconnus
restent hors de cette comparaison : aucun résultat n'est extrapolé.

Pour déterminer si les différences restantes sont limitées aux scripts,
l'audit compare également, **en mémoire seulement**, une empreinte du HTML
neutralisé dont tous les éléments `<script>` ont été retirés. Il ajoute :

- `pagesWithResidualScriptOnlyDifferences` : pages ayant des différences
  après neutralisation des deux champs, mais aucun écart en dehors des scripts
  dans les groupes comparables ;
- `pagesWithResidualOutsideScripts` : pages présentant au moins un écart
  situé en dehors des scripts dans ces groupes ;
- `sameIdentityHtmlDuplicatesIgnoringScripts` : entrées HTML supplémentaires
  identiques lorsque les scripts entiers sont exclus de l'empreinte.

Retirer les scripts ici est **uniquement une méthode de localisation des écarts** :
les scripts peuvent contenir des données importantes pour le navigateur ou
pour l'utilisateur. Ces indicateurs ne sont pas une preuve que les variantes
sont interchangeables. Les pages dont certains fichiers n'ont pas les deux
champs de configuration attendus sont exclues de cette comparaison.

Un niveau de diagnostic supplémentaire distingue les zones où se situent
les différences **en dehors des scripts**. Pour chaque groupe partageant la
même identité de cache, si tous les fichiers contiennent exactement une zone
`<head>` et une zone `<body>` correctement ordonnées, l'audit ajoute :

- `regionEntries` et `regionComparablePages` : nombres d'entrées et de
  pages éligibles à cette comparaison par zones ;
- `pagesWithResidualHeadDifferences` : différences dans `<head>`, hors scripts ;
- `pagesWithResidualBodyDifferences` : différences dans `<body>`, hors scripts ;
- `pagesWithResidualShellDifferences` : différences autour de ces deux zones
  (par exemple attributs de `<html>`) ;
- `pagesWithResidualBodyTextDifferences` : différences dans le texte extrait
  du `<body>` après suppression des balises et des blocs `<style>` ;
- `pagesWithResidualBodyMarkupOnlyDifferences` : différences du `<body>`
  dont le texte extrait est stable dans tous les groupes comparables de
  la page, ce qui suggère une variation d'attributs ou de balisage.

Les compteurs par zone peuvent se recouper : une page peut présenter des
écarts dans `<head>` et dans `<body>`. Le « texte extrait » est une
approximation fondée sur `strip_tags`, **pas** une comparaison du texte
effectivement affiché ou du résultat du parseur MediaWiki. Aucun contenu,
nom de page, User-Agent ou valeur individuelle de la requête n'est publié.
Un document incomplet ou non reconnu est laissé hors de cette classification.

**Aucun HTML n'est modifié sur disque ou lors de l'affichage**, et ces
statistiques ne justifient pas de regrouper automatiquement les navigateurs.
Une même empreinte après neutralisation ne signifie pas que le
`wgRequestId` enregistré dans le cache est celui de la requête courante.

Les compteurs `truncatedPages`, `ignoredEntries` et `racedPages` signalent
les limites de l'échantillon, les fichiers non valides et les invalidations
pendant l'audit. Une entrée dont l'identité interne est cohérente n'est pas
nécessairement la dernière révision du wiki : seul MediaWiki connaît l'identité
courante de chaque page lors de sa consultation.

Cette mesure décompresse volontairement un échantillon de fichiers : l'utiliser
en maintenance, et éviter les très grands seuils sur un serveur occupé. Elle ne
produit ni URL, ni User-Agent individuel, ni contenu de page ; elle ne modifie
pas les fichiers. Les répertoires sont parcourus dans l'ordre du système de
fichiers, sans tirage aléatoire : les résultats ne sont **pas** nécessairement
représentatifs du trafic.

Une identité HTML observée entre variantes n'autorise **pas** à fusionner
automatiquement les User-Agents ou les langues : les futures réponses pourraient
différer. Les regroupements éventuels nécessitent encore des comparaisons sur
les rendus complets représentatifs et des vérifications de cache en intégration.

La clé stricte par URL, User-Agent et préférences linguistiques est conservée
pour éviter les collisions de variantes non validées.

## Nettoyage et désactivation

Le nettoyage temporel est **inactif par défaut** car le TTL vaut 0.
Si un TTL strictement positif a été défini explicitement, il est possible
d'exécuter ponctuellement le nettoyage depuis la racine MediaWiki avec
l'utilisateur PHP :

```sh
php maintenance/run.php MinervaFileCache:prune
```

Avec TTL positif, le nettoyage retire les fichiers expirés ou endommagés. Il parcourt
les répertoires et les variantes progressivement, sans constituer en mémoire
la liste de tous les fichiers du wiki : son empreinte mémoire reste ainsi
limitée même si le cache contient de nombreuses pages. Les nouvelles
entrées enregistrent leur échéance dans l'horodatage du fichier (mtime) :
le nettoyage horaire peut ainsi ignorer rapidement les fichiers encore valides
sans les décompresser. Les anciens fichiers restent compatibles : ils sont
vérifiés puis leur horodatage est migré lors du prochain nettoyage. Cette
optimisation ne remplace jamais la validation de l'échéance et des permissions
lors du service d'une page. Un fichier devenu endommagé tout en conservant un
horodatage futur peut ne pas être effacé immédiatement, mais ne peut pas être
servi comme entrée valide. Les petits fichiers de
verrouillage et de génération sont conservés pour éviter une course avec les
requêtes actives. Surveiller l'espace disque et les inodes, notamment parce que
les User-Agents ont des variantes distinctes.

Le cache est actif par défaut lorsque l'extension est chargée et son stockage
est disponible. Pour revenir immédiatement au rendu mobile habituel :

```php
$wgMinervaFileCacheEnabled = false;
```

Les fichiers existants ne seront plus servis. Il est possible de laisser
l'extension chargée : les invalidations continueront. Pour une suppression
complète du stockage, arrêter d'abord les requêtes PHP qui l'utilisent avant
de retirer son répertoire.

## Compatibilité et tests

Cette version vise **MediaWiki 1.43 uniquement**. Pour préserver les vetos des
autres extensions tout en contournant le seul blocage mobile de MobileFrontend,
l'adaptateur utilise l'accesseur de callbacks de hooks encore présent en 1.43,
mais déprécié depuis 1.41. Il ne modifie aucun hook global. Seul le callback exact
`MobileFrontendHooks::onHTMLFileCache__useFileCache` est ignoré ; tout autre veto
reste actif. Une version de MobileFrontend non reconnue conserve le rendu normal.

L'extension est autonome ; seul le banc d'intégration dépend d'un laboratoire
MediaWiki. Les tests unitaires se lancent avec :

```sh
php extensions/MinervaFileCache/tests/unit.php
```

Le [mode d'emploi des tests d'intégration](tests/README.md) précise les versions,
les commandes et les limites des contrôles. La mesure de 79 % de l'étude initiale
porte sur le prototype et une page synthétique, pas sur le trafic de production
ni sur une garantie de gain de cette extension. Les appels `action=parse` du
mode lecture continuent de suivre leur chemin actuel et leur parser cache.


### Durée des sources du lecteur

La durée d'un fichier Minerva est illimitée par défaut. Le ParserOutput
sert à déterminer si la réponse peut être initialement enregistrée, mais son
délai d'expiration ne limite pas ensuite l'existence du fichier.
Un TTL positif explicite est appliqué sans plafond arbitraire, y compris au-delà
de 30 jours. Les anciennes entrées ayant un marqueur d'expiration à 30 jours
restent utilisables tant que leur identité de page est valide et que le TTL
n'est pas configuré. Le cache Lecture applique séparément son éventuel TTL.
Quand Wikidebates est chargé, le lecteur peut réutiliser ces fichiers après le
cache natif Vector ; l’extension reste installable et utilisable seule.

### Reviewed native graph HTML boundary (disabled by default)

When Wikidebates Core explicitly enables its reviewed native graph
HTML path, the farm's ordinary Article and Minerva boundaries delegate
to the same proof-aware adapter. A refusal never falls back to the
legacy full HTML file. The legacy outage path is refused in reviewed
graph mode. The shared private Minerva store uses a separate identity
format and variant domain for reviewed Vector/Minerva entries. Their
body and SHA-256 proof are published together under the same generation
lock, and their exact parser deadline remains mandatory even when the
legacy file TTL is zero. This storage integrity check is not SQL or
permission authority: Core must validate the full witness on every hit.

HTTP transport is private, no-store and zero age, with early 304
disabled; this does not remove another extension's local cache veto.
Legacy Minerva and Vector behavior stays unchanged when the reviewed
mode is off. Review the paired Core implementation and run actual
FR/EN HTTP integration before enabling either setting. Reviewed payloads use a separate filename suffix under the same page generation.
With TTL zero, ordinary legacy files are retained; the maintenance prune
command removes expired reviewed payloads when the reviewed graph mode is
configured, or with `--reviewed` after rollback. It streams page directories,
skips busy locks, and checks the actual proof deadline rather than trusting mtime.
Prewarm in reviewed mode uses the dedicated graph HTTP diagnostic and never
uses the legacy local shortcut. When Core provides the reviewed admission
method, targeted `--skip-valid` checks the exact mobile variant and its
current SQL witness, reporting `LOCAL_HIT` without a GET only on success.
Otherwise it retains the ordinary HTTP fallback. Resume checkpoints are isolated
by reviewed configuration and cache epochs. This does not certify publication
or authorize replay without the current Core witness.

The public paired HTTP workflow uses the exact tracked Vector and
MobileFrontend revisions plus the pinned public REL1_43 Minerva study
revision. The production Minerva fork is private: its exact tracked
revision must be tested separately in a read-only private runner. A public
workflow pass is not certification of the private fork. Do not copy its
source or supply deployment credentials to a public PR workflow.

Reviewed mode also rejects the early native ActionEntryPoint view/history
shortcut. Only the exact scoped Article eligibility callback can use the
native predicate; outage and rebuild paths remain closed. This guard
works with the disabled or missing reviewed HTML adapter as well.

The reviewed response policy accepts exactly one `Connection: close` field
from MediaWiki's HTTP/1.1 post-send strategy, but never stores or replays it.
Other connection options, nominated fields, duplicate connection headers,
unknown response headers, cookies and nonces continue to veto storage. The
legacy response policy is unchanged.

The disposable HTTP baseline uses database messages and the exact same
project namespace names in CLI and HTTP. A dedicated cold negative test
disables database messages and requires rejection of `X-Response-Substitute`;
lagged-replica responses remain rejected as well. Neither degraded-response
marker is removed or added to the replay allowlist.

The paired Core release is now tracked through the normal coordinated gitlink.
The public HTTP runner and private lab verify the actual Farm tree's Core pin;
there is no separate experimental Core SHA. The coordinator requires both
public FR/EN jobs on subsequent Core and Vector candidates. The exact private
Minerva FR/EN verification remains a separate release prerequisite. This
validation does not itself activate any production reviewed reader or cache.


### Isolated interlanguage HTML files (#398)

The explicit `publishInterlanguageCandidate` / `readInterlanguageSnapshot`
methods reserve `WikidebatesInterlanguageGraphHTML-1` in a distinct
`.interlanguage.reviewed.cache` filename. Ordinary producers and readers
cannot use it. A structural V3 seal is mandatory; the Store does not grant
admission. Core must authenticate the original bytes and historical sources,
observe the live pair and hold its visibility fences through the final
nonblocking generation handoff. Strict predecessors retain their exact
identity, generation and original source deadline. The separately approved
new durable publication mode authenticates the retained generation and, when
the file lifetime exceeds source expiry, both original deadlines. It permits
indirect touches only, not a different revision, contract, skin, epoch,
variant or hard generation. No re-signing or promotion of old strict files.
Prune retains live bytes without rewriting them; hard invalidation removes
the isolated format. Older binaries may prune unknown suffixes on rollback:
review rollback and suspend incompatible cleanup before deploying. Tests use
synthetic seals for Store structure only; they do not prove actual admission.
The paired Core and Interlanguage runtime, private FPM installation and
explicit configuration approvals are separate prerequisites. No setting or
new replay path is enabled by this Farm change alone.
