# Répétition de la désinstallation de SMW et Maps

Ce workflow CI ne modifie ni la configuration de production ni le lock
versionné. Il part du Composer exact de la Ferme, installe d'abord les
extensions puis demande à Composer de les retirer réellement dans le
checkout jetable. Les manifestes générés sont conservés comme artefacts
pour revue, sans écriture sur une branche protégée.

L'opération retire Semantic MediaWiki, Semantic Result Formats et Semantic
Extra Special Properties ainsi que Maps. Elle refuse toute mise à niveau
incidente ou suppression inattendue. Sur le lock actuel, les quatre
extensions et 18 dépendances désormais orphelines doivent disparaître
(y compris les bibliothèques cartographiques et DataValues). Le
gitlink CirrusSearch `3175dbb503462f4fb725dcf3cbaccc4ad6d3afe2` exige
`wikimedia/textcat` 1.3.0 ou 2.0.0 : l'exigence 2.0.0, déjà verrouillée,
devient explicite avant la suppression de SMW.

Les deux langues utilisent le vrai MediaWiki de la Ferme et son Core
épinglé, la base MariaDB jetable et les véritables requêtes HTTP Vector
et Minerva upstream. Le job EN installe aussi VisualEditor, PageForms,
Flow et AbuseFilter ensemble, sans SMW ni Maps installés ni chargeables. Les
anciens tests de compatibilité SMW restent exécutés par leurs workflows
habituels jusqu'à une décision distincte sur leur retrait ou leur isolation.

Le fork Minerva privé, la configuration effective des wikis (dont tout chargement ou réglage Maps), les autres
dépendances locales, le cron, les jobs résiduels et le renouvellement des
certificats doivent encore être vérifiés avant une désinstallation réelle.
Ne pas effacer de table SQL, ne pas lancer de mise à jour générale Composer
et ne pas appliquer un lock généré sur une révision différente sans le
revalider. Le passage de Composer ne constitue pas une attestation du
runtime HTTP de production.
