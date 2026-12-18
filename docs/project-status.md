# État du projet et cycle de vie du portefeuille

Dernière revue : 18 décembre 2026.

**État vérifié : pilote technique sur VPS, mode simulation, arrêt d'urgence actif.** Aucun envoi réel depuis CareerOps, aucun connecteur réel activé. Cette page ne constitue ni une autorisation de production ni un changement de configuration.

## Référence opérationnelle et travaux en cours

- Infrastructure n8n/PostgreSQL sur VPS, accès privé, sauvegardes chiffrées et copies externes. Schéma métier 004 déployé. Les versions documentaires approuvées sont conservées ; restauration isolée de la sauvegarde V2 validée le 18 décembre 2026, puis nettoyage et readiness OK. V3 importée, sauvegarde externe vérifiée et restaurée dans un projet isolé le 18 décembre 2026 ; nettoyage et readiness OK.
- Baseline déployée : `32a62650af363b12c636d43ba44c45923f3ecce3`. Revue opérateur : readiness OK, arrêt d'urgence actif, zéro envoi. Aucun secret ou détail candidat ici.
- PR #17 : moteur documentaire V2.3, 5/5 workflows réussis au commit `5f9d177`. Génération privée de trois variantes d'une page avec texte extractible, 18 faits chacune et polices incorporées Unicode validée par l'opérateur ; revue visuelle et comparative V2.3 réalisée : structure graphique V2.3 explicitement validée par le propriétaire le 18 décembre. Corrections rédactionnelles (articles, accroche et message) au commit `5b9a464`, CI 5/5 PASS, fusion dans main `32fbdec`, CI push 5/5 PASS ; recette privée du rendu corrigé sur le profil V2 approuvé réalisée le 18 décembre : trois PDF A4 d'une page, empreintes SHA-256 concordantes, texte extractible, polices Unicode incorporées, revue visuelle des trois rendus et lecture des trois messages fictifs PASS. Qualification documentaire en simulation ; aucun envoi.
- PR #18 : parcours PDF/registre en simulation, 4/4 workflows réussis au commit `92ea822` ; branche resynchronisée sur les corrections J04 au commit `99d1ee8`, requalification 4/4 PASS, fusion `ea7920e` et CI push 4/4 PASS. Les transports Google sont factices ; workflows n8n et connecteurs réels non certifiés.
- PR #14 et #16 : intégrées à main (`d6d688b`, `5c4f85f`), adaptateurs navigateur et secours en simulation uniquement ; CI de #14 après fusion 5/5 PASS, CI post-fusion #16 5/5 PASS ; intégration locale Chromium 7/7 tests ; qualification des accès et fournisseurs réels restante. Aucune soumission externe.
- PR #21 : socle de suivi recruteurs local, fusion `0886bff` et CI push 4/4 PASS ; persistance et intégration réelle restantes. PR #23 : socle de pilotage agrégé en lecture seule, fusion `1184166` et CI push 4/4 PASS (55 tests unitaires). PR #25 : première recette de volume J10 sur 20 dossiers fictifs, CI 4/4 PASS au commit `cbebb07`, deux fenêtres de quota modélisées, rollback, idempotence, pagination, arrêt d'urgence et restauration chiffrée validés ; ne vaut pas qualification n8n complète ni autorisation de mise en service. Branche resynchronisée au commit `529d571`, requalification 4/4 PASS, fusion `0930316`, CI push 4/4 PASS. PR #26 : 5/5 workflows PASS au commit `a6984ae`, dont le run n8n réel isolé `50294308552` : six cas de garde fictifs PASS, sans réseau ni connecteur ; fusion `1c152a3`, CI push 5/5 PASS. PR #27 : frontière HTTP de lecture authentifiée et recette du runtime n8n relié au SQL fictif, 5/5 tests HTTP locaux et 60/60 tests unitaires CI PASS ; CI branche 4/4 PASS, fusion `582d221`, CI push 4/4 PASS, run `50298889844` : stop, review-only sans réservation, token invalidé et quota bloqué ; restauration AGE PASS. Aucun service runtime ou workflow métier activé sur VPS.

- PR #28 : adaptateur DB-API dédié en lecture seule et fonction SQL à tenant fixe dans la recette isolée. 65 tests unitaires, CI branche 5/5 PASS puis fusion `457e0a8` et CI push 5/5 PASS ; run `50304651158` confirme les droits minimaux, quatre cas n8n et restauration chiffrée. Aucun déploiement VPS.

## Révision main certifiée et recette opérateur

Main code certifiée : `48b9f4f5314cde6a8f0cf7a3a9c7d61c0398a0da` (PR #31, 5/5 workflows push PASS : CI, J04 PDF, Image security, Infrastructure CI, J02 PostgreSQL). Dernière révision récupérée sans déploiement par l'opérateur : `9e3e25461366dc88ef2538c85b6b5bd0bd1914e4` (PR #29). Recette opérateur du 18 décembre 2026 : PASS, récupération exacte de ce SHA sans checkout ni redémarrage ; HEAD déployé inchangé (`32a62650af363b12c636d43ba44c45923f3ecce3`). Readiness OK ; contrôle en lecture seule du schéma 004, V1/V2 approuvées, 26 faits éligibles et deux exclus, permissions, arrêt actif, compteur d'envoi nul et WF00. Empreintes du profil V2 et de la sauvegarde externe conservées. Nouvelle génération privée de trois CV corrigés (18 faits chacun) ; empreintes des trois PDF reçus identiques à celles du journal opérateur, rendu visuel et messages fictifs revus. Preuve opérateur reçue pour #19 ; ce résultat ne vaut pas déploiement ni autorisation de production. Les données privées restent hors Git. Le propriétaire a validé le 18 décembre la nouvelle formulation de maturité pour une version documentaire V3 ; le journal opérateur confirme son import transactionnel, V1/V2 conservées, 28 faits dont 26 éligibles et deux exclus, sauvegarde chiffrée hors VPS vérifiée, WF00, readiness et arrêt actif. Trois CV privés d’une page de revue V2.3 générés sur V3, empreintes et contenu vérifiés ; zéro envoi. La restauration isolée V3 est qualifiée : empreintes V2/V3 et sauvegardes externes conformes, versions V1/V2/V3 et exclusions préservées, tables métier identiques, arrêt actif, WF00, zéro envoi, n8n restauré non démarré ; nettoyage puis readiness OK. Photographie locale des six indicateurs réels du VPS et rendu navigateur confirmés, sans connexion live au serveur. Aucun checkout ni déploiement.

**Recette opérateur J09 — staging hôte du 18 décembre 2026 : PASS après réconciliation.** Révision #31 installée sous /opt/careerops-dashboard (sans checkout de la baseline métier). Le premier staging s'est arrêté avant installation des dépendances ; cause précise non établie. Empreinte du script conservé vérifiée, plan APT contrôlé : uniquement libpq5 et python3-psycopg2 2.9.9, aucune mise à niveau ni suppression, redémarrage d'unattended-upgrades différé. Script qualifié repris sans modification sur VPS : unité chargée inactive et désactivée, compte non interactif, aucune credential, rôle lecteur absent, TLS/HBA inchangés, readiness OK, V3 approuvée, simulation et arrêt actif, zéro envoi, aucun workflow métier activé. Réserve cloud-init maintenue ; aucun redémarrage VPS. L'accès connecté au dashboard, le transport vérifié, les privilèges du lecteur et la restauration après provisionnement restent à qualifier. Le statut CV V3 (« pilote technique sur VPS, en simulation ») reste fidèle ; aucune nouvelle modification du profil approuvé requise.

## Bilan J00–J10 (qualification, pas mise en production)

| Lot | État vérifié / réserve |
|---|---|
| J00 | Cadrage et architecture validés ; gouvernance de la bascule maintenue. |
| J01 | VPS privé, readiness, sauvegarde externe restaurée ; réserves image préversion, egress et qualification réelle maintenues. |
| J02 | Schéma 004 et profils versionnés, restauration V2 vérifiée ; V3 approuvée, copie externe et restauration V3 vérifiées ; arrêt actif. |
| J03 | Qualification et déduplication sur fixtures ; sources réelles à autoriser et vérifier. |
| J04 | Baseline V2.3 corrigée et fusionnée ; recette sur profil V2 privé et revue visuelle des trois CV PASS ; V3 approuvée et trois nouvelles variantes vérifiées. Qualification documentaire en simulation ; personnalisation sur offres réelles et preuves encore soumises à la gouvernance de la bascule. |
| J05 | Recette PDF/registre sur PostgreSQL fictif intégrée à main ; aucun OAuth ni envoi, runtime n8n métier à intégrer. |
| J06 | Playwright hors réseau intégré à main ; parcours réels autorisés et isolation VPS à qualifier. |
| J07 | Secours TinyFish simulé intégré à main ; budget durable et fournisseur non activés. |
| J08 | Réconciliation locale fictive intégrée à main ; persistance et intégration à réaliser. |
| J09 | Interface opérateur HTML privée, lecture seule et aperçus offline implémentés ; interface fusionnée #29, 5/5 workflows push PASS ; photographie réelle V3 du VPS rendue et revue sur navigateur. PR #30 fusionnée et certifiée 5/5 après fusion ; transport TLS et refus d’accès, parcours n8n, restauration des ACL sans LOGIN, quatre signalements SonarCloud et une revue de restauration corrigés. Préflight VPS lecture seule PASS (réseau interne sans port publié, rôle absent, TLS off, dépendance psycopg2 absente, service absent, port libre). Réserve : cloud-init.service, Network Stage, seul service système signalé en échec ; pas de changement réseau ni relance cloud-init. Staging hôte #31 PASS après réconciliation APT ; service installé, inactif et désactivé, aucune credential. Activation TLS/HBA/LOGIN, sauvegarde/restauration après provisionnement et recette live encore réservées. Alertes et métriques durables restantes. |
| J10 | 20 dossiers fictifs, quota, rollback et restauration testés, fusion #25 (CI push 4/4 PASS) ; n8n isolé 6 cas PASS puis fusion #26 ; contrat HTTP de lecture et recette n8n/SQL intégrés sur main et certifiés CI (#27) ; adaptateur DB-API dédié qualifié en CI (#28), provisionnement privé sur VPS, transport sécurisé, orchestration métier complète, recette opérateur du déploiement futur, bascule et mesures réelles restantes. Recette opérateur de récupération sans déploiement et contrôle des documents PASS. |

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



