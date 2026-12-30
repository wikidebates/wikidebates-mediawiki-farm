# Consignes de livraison Wikidebates

- MediaWiki 1.43, PHP 8.4 ; indentation par tabulations.
- Appliquer la politique Git et de livraison de [docs/wikidebates-branch-policy.md](docs/wikidebates-branch-policy.md), notamment la section « Fusion native après autorisation de la livraison (#992) », à Farm, Core et aux composants actifs de Wikidebates.
- Une fois la PR de cette mission explicitement autorisée et toutes les validations pertinentes non obligatoires terminées, préférer la fusion native GitHub sur la tête exacte revue si seuls des checks obligatoires restent en attente. Ne jamais contourner une protection, présumer une recette de production ni fusionner une PR d'un autre chantier. Ne pas activer la fusion native sur les brouillons de validation ou les candidats Farm gérés par le coordinateur.

## Sobriété du développement (Core #552)

- Avant toute branche ou PR, rechercher le besoin dans les issues, PR ouvertes et fermées, branches, code canonique et documentation de l'organisation ; vérifier aussi les composants installés si pertinent. Identifier le chantier de référence, les travaux concurrents et le seul delta utile. En cas de recouvrement, coordonner ou compléter l'existant plutôt que repartir de zéro.
- Appliquer la [procédure de développement sobre et de suivi des PR](docs/wikidebates-branch-policy.md#développement-sobre-et-cycle-de-vie-des-pr) à chaque mission de développement, y compris les reprises. Utiliser les issues et PR existantes pour consigner décisions, dépendances, preuves et prochaine action ; ne pas créer un registre parallèle. Préserver les procédures propres aux composants, les frontières d'autorisation et la confidentialité.
- Grouper les lectures et modifications cohérentes ; ne pas répéter une recherche, une analyse, un test ou une demande d'arbitrage sans changement pertinent. Réutiliser les preuves dont les entrées et les conditions sont encore valides. Tous les contrôles requis, protections et preuves de sécurité demeurent obligatoires. Préférer le delta minimal, un commit cohérent et les workflows existants à une nouvelle infrastructure sans bénéfice démontré.
- Suivre les actions autorisées jusqu'à leur résultat effectif ; un test en cours, une PR créée ou fusionnée n'est pas un achèvement. Traiter les actions indépendantes pendant une attente et ne solliciter le propriétaire que pour une décision manquante ou une autorisation indépendante réellement requise.

## Confidentialité avant publication

- Vérifier la visibilité réelle du dépôt et relire le diff, tests, commentaires, titres de commits/PR, issues et artefacts CI avant publication. Le code portable n'est public que si son contenu est publiable.
- Ne pas publier les réglages de défense réellement appliqués, exceptions, seuils effectifs, règles WAF, journaux, diagnostics de contournement, topologie privée ou procédures spécifiques. Utiliser des exemples fictifs; garder la configuration et les constats opérationnels privés. Aucun secret dans Git, même privé. En cas de doute, revoir en privé avant toute publication.
- Les composants MCP portables et leurs tests appartiennent au dépôt public MCP sous réserve de cette revue; l'intégration et le déploiement spécifiques restent privés. Ne pas dupliquer le code. Respecter les circuits de livraison existants.
