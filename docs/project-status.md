# État du projet et cycle de vie du portefeuille

Dernière revue : 18 décembre 2026.

**État vérifié : pilote technique sur VPS, mode simulation, arrêt d'urgence actif.** Aucun envoi réel depuis CareerOps, aucun connecteur réel activé. Cette page ne constitue ni une autorisation de production ni un changement de configuration.

## Référence opérationnelle et travaux en cours

- Infrastructure n8n/PostgreSQL sur VPS, accès privé, sauvegardes chiffrées et copies externes. Schéma métier 004 déployé. Les versions documentaires approuvées sont conservées ; restauration isolée de la dernière sauvegarde externe validée le 18 décembre 2026, puis nettoyage et readiness OK.
- Baseline déployée : `32a62650af363b12c636d43ba44c45923f3ecce3`. Revue opérateur : readiness OK, arrêt d'urgence actif, zéro envoi. Aucun secret ou détail candidat ici.
- PR #17 : moteur documentaire V2.3, 5/5 workflows réussis au commit `5f9d177`. Génération privée de trois variantes d'une page avec texte extractible, 18 faits chacune et polices incorporées Unicode validée par l'opérateur ; revue visuelle et comparative V2.3 réalisée : structure graphique retenue, réserves rédactionnelles mineures et validation utilisateur finale à conserver.
- PR #18 : parcours PDF/registre en simulation, 4/4 workflows réussis au commit `92ea822`. Les transports Google sont factices ; workflows n8n et connecteurs réels non certifiés.
- PR #14 et #16 : adaptateurs navigateur et secours, intégration locale Chromium 7/7 tests et CI verte ; qualification des accès et fournisseurs réels restante. Aucune soumission externe.
- PR #21 : socle de suivi recruteurs local, CI 4/4 verte ; persistance et intégration réelle restantes. PR #23 : socle de pilotage agrégé en lecture seule, CI 4/4 verte. PR #25 : première recette de volume J10 sur 20 dossiers fictifs, CI 4/4 PASS au commit `cbebb07`, deux fenêtres de quota modélisées, rollback, idempotence, pagination, arrêt d'urgence et restauration chiffrée validés ; ne vaut pas qualification n8n complète ni autorisation de mise en service.

## Mise à jour du CV et des preuves

Le statut d'un projet est une donnée évolutive, distincte de ses réalisations techniques historiques. À chaque fusion significative, recette, publication de release, changement de mode ou rollback :

1. Vérifier la révision Git, la CI, les preuves de recette et, si pertinent, les journaux opérateur. Distinguer une branche en revue, une fonctionnalité déployée et une fonctionnalité opérationnelle.
2. Actualiser cette page, le README et la feuille de route si nécessaire. Une CI verte seule ne prouve pas une mise en production.
3. Vérifier les faits documentaires du portefeuille privé susceptibles d'être devenus obsolètes, notamment le statut CareerOps et les technologies/résultats nouvellement démontrés. Préparer une nouvelle version documentaire avec références exactes et revue du propriétaire ; conserver les versions précédentes et les exclusions. Ne pas modifier automatiquement les faits approuvés.
4. Après approbation, régénérer les CV concernés et vérifier la fidélité, la pertinence et le rendu. Ne jamais mettre les données candidat ou les documents générés dans Git.

## Vocabulaire de maturité

| Étape | Formulation CV possible | Condition nécessaire |
|---|---|---|
| Développement | Projet en développement | Fonctionnalités démontrables, pas de déploiement attesté |
| Pilote technique | Plateforme déployée sur VPS, en simulation | Infrastructure et recette de simulation attestées ; aucun envoi réel |
| Pilote réel limité | Plateforme en phase pilote | Autorisation explicite, contrôles J10 et premières opérations réelles vérifiées |
| Mise en service | Plateforme opérationnelle | Recette finale, bascule autorisée, preuves de fonctionnement et suivi |
| Version stable | Plateforme opérationnelle, version stable | Release qualifiée, métriques observées et procédure de rollback vérifiée |

En cas d'arrêt ou rollback, revoir le statut avant toute nouvelle candidature ; ne pas déduire la production d'une date, d'une release ou d'un pourcentage d'avancement. Les objectifs de volume et d'automatisation ne deviennent des résultats CV qu'après mesure et validation.
