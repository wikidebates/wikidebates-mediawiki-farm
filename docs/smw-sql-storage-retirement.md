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
officiel et les descripteurs de lecture existants (aucune nouvelle
approbation), verifie les deux certificats et controle chaque base.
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
Le script verifie chaque table restante contre son recu et renouvelle
les certificats avant et apres suppression. Le lecteur natif n'est
ni reconfigure ni reconstruit.

Si une operation est interrompue, conserver les sauvegardes et reprendre
avec le meme repertoire affiche par PRIVATE_BACKUP :

```sh
python3 maintenance/retireSmwTables.py --apply --resume /chemin/prive/retirement-XXXX
```

Une sauvegarde incomplete ne peut pas autoriser de suppression ; utiliser
un nouveau repertoire si le dump initial a echoue, sans effacer l'ancien.
Une table deja absente ne sera pas recreee. Le retour
RETIREMENT=FR_EN_TABLES_REMOVED confirme les controles SQL et les fences
FR/EN, pas une verification de tous les processus PHP-FPM. Verifier aussi
les six panneaux HTTP et les pages ordinaires. Conserver les dumps hors
web ; un retour arriere SQL necessiterait une restauration explicite des
tables dans la base correspondante, jamais un retour Git force.

Le test CI cree des tables et donnees factices (dont des blobs binaires),
verifie les refus, supprime et restaure le dump sur MariaDB 11.8.
Il ne lit ni ne modifie aucune base de production.
