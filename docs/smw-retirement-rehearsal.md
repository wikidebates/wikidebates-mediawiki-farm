# Désinstallation de SMW et Maps

Les fichiers Composer versionnés retirent les quatre extensions
(Semantic MediaWiki, Semantic Result Formats, Semantic Extra Special
Properties et Maps) et exactement 18 dépendances orphelines. Les 68
paquets de production conservés et les dépendances de développement
gardent leurs enregistrements verrouillés. TextCat 2.0.0 reste une
dépendance explicite de la Ferme pour CirrusSearch.

Les deux blobs Composer du retrait initial (#557, b5552bc5f637) sont
identiques aux fichiers générés par la répétition FR/EN réussie
(Actions 48143943130). La preuve historique compare ces deux verrous
immuables et vérifie exactement les suppressions et la conservation des
autres enregistrements. Sur chaque nouveau candidat, la CI vérifie
séparément l'absence des dépendances retirées (y compris de développement)
et la présence des dépendances communes requises, sans figer les correctifs
Composer non liés. Elle installe réellement l'ancien verrou, puis le verrou
du candidat courant et vérifie la désinstallation physique. Elle
exécute les tests HTTP MariaDB FR/EN et les tests combinés avec
PageForms, VisualEditor, Flow et AbuseFilter. Les tests combinés
utilisent désormais le runtime natif sans SMW par défaut. Les anciens
tests SMW du Core restent isolés dans leurs propres laboratoires.

## Production

Ce changement Git seul ne désinstalle rien sur le serveur. Avant
d'appliquer le verrou, vérifier la désactivation effective des quatre
extensions sur chaque wiki, les tâches résiduelles et les lecteurs
natifs. Utiliser le verrou commun de déploiement. Sauvegarder le verrou
et la configuration existants, puis appliquer le nouveau verrou avec
composer install, jamais composer update. Les extensions déjà
déchargées ne doivent pas être réactivées pour supprimer les tables.

Ne pas effacer de table par motif générique. La suppression SQL doit
utiliser un inventaire explicite de tables SMW, une sauvegarde privée
vérifiable, et les vérifications des bases et du graphe natif. Elle
reste une opération distincte, y compris pour les wikis non FR/EN.
Vérifier après désinstallation la présence de TextCat, l'absence des
quatre extensions et les six panneaux HTTP FR/EN. La CI avec Minerva
upstream ne prouve pas l'état du fork privé ou du PHP-FPM réel.
