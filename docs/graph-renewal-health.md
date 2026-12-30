# Surveillance du renouvellement du graphe (FR et EN)

Le cron de maintenance natif demeure le seul écrivain du graphe. Ce
contrôle indépendant ne renouvelle aucune lease, ne modifie aucun
descripteur, ne prend aucun verrou et ne lance ni PHP ni SQL.

Après installation de cette version Farm, exécuter sous le compte propriétaire
du cron :

```sh
python3 /home/users/webmaster/www/farm.wikidebates.org/w/maintenance/inspectGraphRelease.py --cron-health
```

Le résultat JSON est limité aux indicateurs de santé (aucun hash, nom de
base de données, chemin privé ou contenu de révision). Code 0 : une
maintenance ordinaire FR et EN réussie est attestée depuis au plus 180
secondes, et les deux échéances consignées sont encore futures. Code 1 :
preuve absente, périmée, transition en cours ou observation impossible.
Le dernier rapport de prévalidation ordinaire disponible indique, séparément
pour chaque langue, ready, database, installation, shared_review et soit
runtime (contrat historique), soit relation (contrat relationnel observé).
Le mode relationnel exige la preuve de base/schéma/capture/revue exacte
et un événement de maintien relationnel attestant la même capture.
Un reçu de handoff ou de maintien sous deployment hold ne prouve pas
un renouvellement ordinaire ; zéro pending et certificat publié restent
requis dans les deux modes.
Un seul rapport en échec ne fait pas disparaître une preuve récente encore
valide; après trois minutes sans renouvellement admissible, l'état devient
`stale` ou `unavailable`. Une échéance consignée expirée déclenche un
échec indépendamment de l'âge du rapport.

Pour recevoir une alerte, rattacher cette commande à la supervision existante
ou à une tâche distincte configurée pour notifier les sorties/échecs. Exemple
de commande shell pour un cron muni de la livraison habituelle de mails (elle
n'écrit rien sur la sortie standard lorsque l'état est sain) :

```sh
result=$(timeout 15s python3 /home/users/webmaster/www/farm.wikidebates.org/w/maintenance/inspectGraphRelease.py --cron-health) || { printf '%s\n' "Graph renewal unhealthy: $result"; exit 1; }
```

Configurer l'exécution chaque minute, avec une alerte sur code 1, dédupliquée
par le système de supervision si disponible. Vérifier la livraison des messages :
la seule définition du cron n'implique pas que le serveur délivre les mails.
Une indisponibilité de la supervision elle-même doit être détectée par son
mécanisme de heartbeat; ce contrôle ne peut pas s'alerter s'il ne tourne plus.
Ne pas remplacer le cron de maintenance par cette commande.

Cette observation est fondée sur les reçus privés du mainteneur, pas sur
une interrogation en temps réel du fence SQL ou des lecteurs HTTP. Elle
n'atteste pas l'origine cron d'une exécution manuelle. Pour prouver trois
renouvellements ordinaires distincts, utiliser le contrôle existant
`--verify-cron` sans exécution manuelle simultanée. Pour un déploiement,
suivre aussi la procédure de revue et les vérifications des lecteurs FR/EN.
