# Consignes de livraison Wikidebates

- MediaWiki 1.43, PHP 8.4 ; indentation par tabulations.
- Appliquer la politique Git et de livraison de [docs/wikidebates-branch-policy.md](docs/wikidebates-branch-policy.md), notamment la section « Fusion native après autorisation de la livraison (#992) », à Farm, Core et aux composants actifs de Wikidebates.
- Une fois la PR de cette mission explicitement autorisée et toutes les validations pertinentes non obligatoires terminées, préférer la fusion native GitHub sur la tête exacte revue si seuls des checks obligatoires restent en attente. Ne jamais contourner une protection, présumer une recette de production ni fusionner une PR d'un autre chantier. Ne pas activer la fusion native sur les brouillons de validation ou les candidats Farm gérés par le coordinateur.
