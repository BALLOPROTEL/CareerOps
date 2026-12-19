# CareerOps AI

Plateforme personnelle d'automatisation de recherche d'emploi : qualification des offres, CV personnalisés, candidature, suivi et réponses courantes aux recruteurs.

**État au 19 décembre 2026 : pilote technique déployé sur VPS, mode simulation uniquement, arrêt d’urgence actif.** Le schéma métier 004 et le dashboard opérateur privé en lecture seule sont déployés et qualifiés techniquement ; le dashboard reste volontairement sans démarrage automatique. La recette navigateur Windows via tunnel SSH est confirmée (19 décembre) ; l'actualisation manuelle et automatique est qualifiée techniquement sur le VPS (PR #37, revue visuelle post-actualisation restante). Les pages métier privées et l'orchestration n8n restent à qualifier et déployer séparément. Aucun connecteur réel activé, aucun envoi réel depuis ce projet. Voir [état vérifié et règles de mise à jour du portefeuille](docs/project-status.md).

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

