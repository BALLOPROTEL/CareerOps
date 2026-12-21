# CareerOps AI

Plateforme personnelle d'automatisation de recherche d'emploi : qualification des offres, CV personnalisés, candidature, suivi et réponses courantes aux recruteurs.

**Priorité au 21 décembre 2026 : MVP métier — [10 offres réelles, 10 CV personnalisés, zéro envoi](docs/mvp-review.md).** Gel des évolutions non indispensables. Dernière preuve opérateur VPS : 20 décembre ; pilote privé en simulation, arrêt d’urgence actif, dashboard et pont HTTPS, zéro envoi CareerOps. Le stockage chiffré a passé les recettes CI #56/#57 ; aucune nouvelle opération ni activation VPS. La page privée de revue du MVP doit encore être qualifiée et reçue par l'opérateur sur données réelles. Elle ne modifie pas le dashboard déployé. Voir [état vérifié](docs/project-status.md).

## Objectifs
- 10 candidatures pertinentes par jour, priorité aux annonces ouvertes ; spontanées en complément.
- 90 % d'automatisation du travail répétitif (objectif à mesurer, pas une promesse de taux de soumission).
- Traçabilité de chaque action, non-duplication, protection des données et arrêt immédiat des envois.
- France, priorité Île-de-France ; date de prise de poste non éliminatoire, disponibilité réelle toujours indiquée.

## Démarrage développeur
Python 3.12+ (aucune dépendance externe pour J00).
```bash
python -m unittest discover -s tests -v
```

## Documentation
- [Cadrage et critères d'acceptation](docs/product.md)
- [Architecture et décisions](docs/architecture.md)
- [Sécurité et confidentialité](SECURITY.md)
- [Feuille de route](docs/roadmap.md)
- [Préparation du VPS](docs/vps.md)
- [Comparatif VPS](docs/j01-vps-comparison.md)
- [Runbook infrastructure J01](docs/j01-deployment.md)

La tâche ChatGPT actuelle reste seule responsable des envois réels jusqu'à une bascule explicite, après recette et réconciliation du registre. Ne jamais placer de données candidat, CV réels, secrets ou exports d'e-mails dans Git.


