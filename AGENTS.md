# Consignes de livraison Wikidebates

- MediaWiki 1.43, PHP 8.4 ; indentation par tabulations.
- Appliquer la politique Git et de livraison de [docs/wikidebates-branch-policy.md](docs/wikidebates-branch-policy.md), notamment la section « Fusion native après autorisation de la livraison (#992) », à Farm, Core et aux composants actifs de Wikidebates.
- Une fois la PR de cette mission explicitement autorisée et toutes les validations pertinentes non obligatoires terminées, préférer la fusion native GitHub sur la tête exacte revue si seuls des checks obligatoires restent en attente. Ne jamais contourner une protection, présumer une recette de production ni fusionner une PR d'un autre chantier. Ne pas activer la fusion native sur les brouillons de validation ou les candidats Farm gérés par le coordinateur.

## Confidentialité avant publication

- Vérifier la visibilité réelle du dépôt et relire le diff, tests, commentaires, titres de commits/PR, issues et artefacts CI avant publication. Le code portable n'est public que si son contenu est publiable.
- Ne pas publier les réglages de défense réellement appliqués, exceptions, seuils effectifs, règles WAF, journaux, diagnostics de contournement, topologie privée ou procédures spécifiques. Utiliser des exemples fictifs; garder la configuration et les constats opérationnels privés. Aucun secret dans Git, même privé. En cas de doute, revoir en privé avant toute publication.
- Les composants MCP portables et leurs tests appartiennent au dépôt public MCP sous réserve de cette revue; l'intégration et le déploiement spécifiques restent privés. Ne pas dupliquer le code. Respecter les circuits de livraison existants.
