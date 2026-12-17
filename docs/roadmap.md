# Roadmap J00–J10

| Lot | Livrable | Critère de sortie |
|---|---|---|
| J00 | Cadrage, architecture, règles et noyau d'états | PR revue, tests unitaires verts |
| J01 | VPS, Docker Compose, PostgreSQL, n8n, sauvegardes | Accès privé, healthchecks, restauration vérifiée |
| J02 | Profil versionné, consentement et schéma SQL | Fixtures synthétiques, migrations et isolation |
| J03 | Collecte et qualification multi-sources | Sources autorisées, déduplication testée |
| J04 | Générateur CV et messages | PDF ATS, contrôle visuel et factualité |
| J05 | Gmail OAuth et registre | Simulation puis pilote autorisé ; preuves et rejets |
| J06 | Adaptateurs Playwright | Parcours permis, tests sur ATS fictifs, blocages explicites |
| J07 | TinyFish optionnel et exceptions | Budget, limites, reprise humaine, aucune protection contournée |
| J08 | Réconciliation et réponses recruteurs | États vérifiés, idempotence, validation des réponses sensibles |
| J09 | Dashboard et observabilité | Métriques, alertes, budget, kill switch |
| J10 | Recette, sécurité et migration | Pilote mesuré, sauvegarde restaurée, bascule autorisée, rollback |

Priorité au chemin vertical J01–J05 ; ajouter les navigateurs ensuite. Pas d'envoi réel depuis la nouvelle plateforme avant validation. Maintenir l'automatisation ChatGPT existante pendant le développement. Éviter les architectures distribuées prématurées.
