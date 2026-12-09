# Inventaire final du wikicode après SMW

L'inventaire SQL de retrait et le renouvellement des certificats ont été
validés séparément. Cet audit ne nécessite ni SMW, ni nouvelle approbation
du graphe, ni purge, ni déploiement du code HTTP.

- Lire les révisions courantes et leurs slots accessibles via RevisionLookup.
- Identifier les anciennes plages d'espaces de noms par identifiant SQL,
  même si le nom n'est plus enregistré. 106/107 (formulaires) sont exclus.
- Distinguer les signaux lexicaux, les exemples/commentaires et les archives
  3200/3201 effectivement non inclusibles. Ce n'est pas un interpréteur.
- Relever les dépendances natives stockées vers les espaces candidats et
  les modèles contenant des signaux directs. Les liens peuvent être périmés.
- Comparer deux parcours des identités courantes sur le primaire, sans
  prétendre disposer d'un instantané transactionnel. Les révisions masquées
  ou illisibles sont signalées, jamais dévoilées. Aucun source brut exporté.

Exécution sous le verrou **partagé** de la Ferme, depuis la racine MediaWiki,
avec MW_INSTALL_PATH pointant sur celle-ci (y compris depuis une extraction
privée des deux fichiers). Utiliser --wiki et --language concordants. Lancer
les six wikis séquentiellement, conserver la sortie JSONL privée et examiner
les résumés. Un scan incomplet reste exploitable comme inventaire provisoire,
jamais comme autorisation d'archivage.

Les pages et liens signalés ne constituent pas une liste de suppression.
Une page peut combiner un ancien appel et un usage natif indispensable.
Les formulaires, la recherche vectorielle, les modèles actifs et les
historiques doivent être conservés. Une prochaine étape devra utiliser des
modifications et déplacements MediaWiki normaux, avec contrôle d'identité
et des collisions, sans SQL UPDATE/DELETE. L'inventaire ne prouve rien
concernant les consommateurs externes ni le code dynamique arbitraire.
