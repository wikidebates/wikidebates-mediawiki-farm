# Retrait des tables SMW historiques

Le retrait de Composer et le retrait des tables SQL sont distincts.
Le code SMW peut deja etre absent : ne jamais le reactiver pour supprimer
ses donnees derivees. Les tables natives du graphe et les tables MediaWiki
ordinaires ne font pas partie de cette operation.

## Procedure sur dialectica

Apres validation de cette livraison, depuis la racine MediaWiki :

```sh
python3 maintenance/retireSmwTables.py
```

Le mode par defaut ne modifie aucune table et n'ecrit aucun certificat.
Il inventorie les six wikis, les extensions chargees, les anciennes tables
et les jobs SQL qui portent un nom SMW/SRF/SESP/Maps. Les fichiers de
diagnostic sont prives. Les files de jobs externes et les crons ne peuvent
pas etre attestes par une requete SQL : verifier qu'aucun ancien worker ou
cron SMW ne subsiste. Les quatre wikis hors FR/EN sont inventoriees mais
pas supprimes, faute de la meme preuve de migration native.

Apres revue de l'inventaire, pour FR et EN uniquement :

```sh
python3 maintenance/retireSmwTables.py --apply
```

Le script prend le verrou exclusif de la Ferme, reutilise le lanceur
officiel pour verifier la provenance des migrations terminees, les
descripteurs de lecture actifs, l'identite des bases, les empreintes des
tables natives et des 21 triggers de capture (aucune nouvelle approbation).
La duree restante d'un certificat de lecture ne conditionne pas le retrait
des anciennes donnees derivees : un certificat expire ou un runtime
incompatible n'efface pas cette preuve de migration. La maintenance et
l'admission des lecteurs ne sont pas assouplies.

Les jobs SQL exactement nommes smw.update sont archives dans un fichier
JSON prive (toutes les colonnes encodees en base64, valeurs null intactes),
puis supprimes par leurs identifiants dans une transaction InnoDB. Les
autres jobs ne sont jamais supprimes. Un autre type de job retire reste
a examiner. Aucune execution des anciens jobs n'est necessaire.
Il fait une sauvegarde MariaDB SQL par wiki dans un repertoire prive
0700 sous `~/files/wikidebates-smw-backups/`, hors arborescence web.
Le fichier SQL 0600 contient la structure et les donnees des seules
tables identifiees. La sauvegarde doit se terminer sans erreur, contenir
exactement les tables inventoriees et correspondre aux empreintes,
comptages et checksums avant/apres. Le fichier client temporaire est
prive et supprime apres le dump. Aucun secret n'est affiche.

Les deux sauvegardes sont verifiees avant le premier DROP. Les tables
reconnues utilisent les noms et signatures de colonnes du SQLStore
SMW, notamment smw_object_ids, smw_meta, smw_di_* et smw_fpt_*.
Une table non reconnue, une vue, une cle etrangere ou un trigger
dependant de SMW interrompt l'operation ; aucun DROP par wildcard.
Le script verifie chaque table restante contre son recu et recontrole
la preuve de migration avant et apres suppression. Si les deux runtimes
sont compatibles avec leurs descripteurs existants, il tente un passage
normal du mainteneur apres le retrait. Sinon il signale
NATIVE_READERS=REVIEW_REQUIRED : une revue du runtime reste necessaire,
mais il ne cree pas de nouvelle autorisation. Le lecteur natif n'est
ni reconfigure ni reconstruit.

Si une operation est interrompue, conserver les sauvegardes et reprendre
avec le meme repertoire affiche par PRIVATE_BACKUP :

```sh
python3 maintenance/retireSmwTables.py --apply --resume /chemin/prive/retirement-XXXX
```

Une sauvegarde incomplete ne peut pas autoriser de suppression ; utiliser
un nouveau repertoire si le dump initial a echoue, sans effacer l'ancien.
Une table deja absente ne sera pas recreee. Le retour
RETIREMENT=FR_EN_TABLES_REMOVED confirme la suppression SQL, pas le
fonctionnement des lecteurs. NATIVE_READERS=RENEWED confirme separement
les fences FR/EN apres renouvellement. Verifier aussi les six panneaux
HTTP et les pages ordinaires.  Conserver les dumps hors
web ; un retour arriere SQL necessiterait une restauration explicite des
tables dans la base correspondante, jamais un retour Git force.

Le test CI cree des tables et donnees factices (dont des blobs binaires),
verifie les refus, supprime et restaure le dump sur MariaDB 11.8.
Il verifie aussi l'archivage binaire des jobs, la conservation des autres
jobs et le rollback d'une suppression interrompue.
Il ne lit ni ne modifie aucune base de production.

## Anciennes tables du cache Wikidebates (operation distincte)

Les tables `wd_smw_entity_revisions` (compteurs d'entites SMW) et
`wd_smw_purge_state` (recus de purge) ne sont pas les tables SQLStore.
L'inventaire de production du 9 decembre 2026 les a trouvees uniquement
sur FR et EN, sans cle etrangere ni trigger associe. La suppression des
85 tables SQLStore a deja eu lieu ; ne pas relancer cette operation.
Apres deploiement coordonne et validation de la maintenance autonome :

```sh
python3 maintenance/retireSmwTables.py --legacy-cache
python3 maintenance/retireSmwTables.py --legacy-cache --apply
```

Le premier appel est un inventaire ; le second applique la meme chaine
verifiee de preuve de migration, sauvegarde binaire SQL et verification
avant le premier DROP. Les sauvegardes sont separees dans
`~/files/wikidebates-smw-cache-backups/` ; les recus ne sont jamais
interchangeables avec ceux du SQLStore. Seuls les deux noms et signatures
de colonnes connus sont autorises (InnoDB). Les autres wd_smw_* ou
les dependances detectees bloquent la suppression. Aucune suppression de
job n'est autorisee dans ce mode. Avant application, verifier aussi les
crons, workers et configurations externes au depot ; le controle Git
verifie les sources runtime suivies, pas tout code local ou externe.
La reprise utilise le meme mode et le repertoire PRIVATE_BACKUP :

```sh
python3 maintenance/retireSmwTables.py --legacy-cache --apply --resume /chemin/prive/retirement-XXXX
```

Le resultat attendu est `RETIREMENT=FR_EN_LEGACY_CACHE_REMOVED`.
La maintenance normale et les controles HTTP restent distincts de la
preuve de retrait. Ne pas lancer pendant l'observation passive du cron.
