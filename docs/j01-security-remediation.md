# J01 — suivi des remédiations, 17/12/2026

Statut : BLOQUÉ POUR DÉPLOIEMENT. Aucun conteneur applicatif sur VPS. Ne pas fusionner la PR #5 tant que le gate des images réellement retenues n'est pas vert ; pas d'ignore-unfixed, pas d'ignorefile ni de seuil réduit.

## Baseline mesurée (run 50034979462)
- PostgreSQL 17.12-bookworm : 97 signalements OS (94 HIGH, 3 CRITICAL) et 31 sur gosu/Go (30 HIGH, 1 CRITICAL), total 128. Exemples critiques : CVE-2025-7458, CVE-2026-6653, CVE-2023-45853, CVE-2025-68121.
- n8n 3.6.6 : 51 signalements (49 HIGH, 2 CRITICAL). CVE-2026-126837 sur deux installations mongodb 6.11.0 et 6.21.0 ; correction annoncée 7.8.0. Autres packages : tar 7.5.21/7.5.22, tedious 20.0.5, @intlify/core-base, @intlify/shared et vue-i18n 11.4.14. Compter occurrences Trivy, pas CVE uniques.
- Source : https://github.com/BALLOPROTEL/CareerOps/actions/runs/50034979462

## PostgreSQL
Variante officielle 17.12-alpine3.25, même version majeure/mineure ; pas de données existantes à migrer. Alpine fournit moins de bibliothèques OS héritées de Debian Bookworm. Image dérivée avec mises à jour apk et remplacement réel du binaire gosu par su-exec (gestion de privilèges Unix, installé depuis les dépôts Alpine signés). L'entrypoint officiel utilise gosu uniquement pour exécuter son script sous postgres. Vérifier UID/GID, processus PID 1 non-root, initialisation, authentification TCP, redémarrage, sauvegarde et restauration. Alpine utilise musl : vérifier locale/collation et extensions avant usage réel ; pas de réutilisation de volume Bookworm.
Le résultat de scan et de CI reste à vérifier. Les mises à jour apk rendent la construction dépendante du dépôt à l'instant de build. Avant déploiement, figer le digest du parent et publier/transférer l'image finale effectivement scannée et testée ; ne pas assimiler un rebuild non scanné à cette preuve.

## n8n
Version stable officielle la plus récente vérifiée via GitHub : n8n@3.6.6, publiée le 17/12/2026. La 3.7.1 du 16/12 est explicitement prerelease ; scan séparé de qualification seulement. Ne pas la promouvoir automatiquement. Les correctifs MongoDB et tar impliquent des changements majeurs, et vue-i18n peut être intégré au bundle compilé : pas de remplacement aveugle de fichiers dans node_modules. Préférer une release stable upstream corrigée ; sinon qualifier un rebuild depuis sources avec lockfile vérifié, mises à jour compatibles et tests fonctionnels, avant nouveau scan complet. Les vulnérabilités non corrigées restent bloquantes.
Sources : https://github.com/n8n-io/n8n/releases/tag/n8n%403.6.6 ; https://github.com/n8n-io/n8n/releases/tag/n8n%403.7.1 ; https://hub.docker.com/_/postgres ; https://github.com/docker-library/postgres ; https://github.com/tianon/gosu/releases/tag/1.20 .

## Gate final
1. CI métier et CI infrastructure vertes sur le SHA final ; scan complet des images réellement retenues, zéro HIGH/CRITICAL selon Trivy (y compris sans correctif).
2. Geler les images par digest/ID et s'assurer que la même construction est scannée et testée ; conserver les preuves. Aucun déploiement d'une variante non qualifiée.
3. Vérifier les accès SSH après durcissement, puis déployer en simulation sur le VPS Contabo, tests réseau, ressources, backup/restauration hors VPS. J01 reste ouvert jusqu'à recette réelle. Aucun envoi de candidature, automatisation ChatGPT inchangée.

## Qualification R2 — résultats intermédiaires et décision
- Run 50037521221 : PostgreSQL R1 a réduit les signalements de 128 à 31 (30 HIGH, 1 CRITICAL). Trivy détecte encore gosu dans les couches héritées, malgré le remplacement fonctionnel ; aucune exclusion acceptée. R2 reconstruit l'image finale à partir du système de fichiers corrigé, sans distribuer les anciennes couches. Conserve base de paquets, licences, métadonnées et paramètres runtime. Vérification additionnelle de toutes les couches du tar Docker : aucun ancien exécutable gosu, seulement le lien vers su-exec. Le scan intégral reste obligatoire.
- Run 50037521319 : démarrage, non-root, sauvegarde, restauration et redémarrage R1 réussis. À rejouer sur R2.
- Run 50037521542 : n8n 3.7.1 officielle (préversion) = zéro signalement HIGH/CRITICAL dans les composants analysés par Trivy. Empreinte registre : sha256:79fc8a8535736dcfec4435737a6ff263282f2ebae19cd9cf53505fff2dd439f6. Le catalogue source 3.7.1 indique mongodb 7.9.1, tar 8.1.6, vue-i18n 11.4.27 ; le scan a confirmé l'absence des signalements détectés en 3.6.6. Trivy n'identifie pas la distribution OS dans l'image n8n (family none) ; ne pas assimiler zéro finding à une garantie générale de sécurité.
- La branche PR #5 utilise désormais cette préversion épinglée **uniquement en qualification** afin de tester la compatibilité n8n/PostgreSQL. La version stable la plus récente reste 3.6.6 (encore 51 signalements). Ne pas fusionner ni déployer la préversion sans décision explicite du propriétaire pour un pilote en simulation, ou attendre/qualifier une stable corrigée. Pas de production ni envoi réel. Le scan de préversion seul n'est pas une autorisation de déploiement.
- La CI infrastructure scanne également les images exactes qu'elle vient de tester, sans rebuild intermédiaire. Avant installation sur VPS, figer/transférer le même artifact ou reconstruire puis scanner et tester exactement les images locales, sans démarrage d'un build non validé. Les seuils restent HIGH/CRITICAL, exit code 1, aucun filtrage.

## Couverture OS n8n — contrôle complémentaire
Run 50038311654 : les deux images de qualification R2 et n8n 3.7.1 ont passé le scan standard, et le contrôle de toutes les couches R2 confirme l'absence de l'ancien binaire gosu. Trivy reconnaît PostgreSQL Alpine 3.25.1 ; il ne détecte pas automatiquement la distribution de n8n (family none).
La source officielle de n8n 3.7.1 (docker/docker-bake.hcl et docker/images/n8n-base/Dockerfile) identifie le runtime DHI Alpine 3.24. Le contrôle complémentaire conserve le scan standard puis utilise l'option Trivy documentée --distro alpine/3.24, exige un inventaire OS non vide dans le rapport JSON, et refuse tout HIGH/CRITICAL. Il est lié au digest exact de l'image candidate ; toute autre version exige une revue de provenance. Si l'inventaire n'est pas reconnu, analyser un SBOM fiable de l'image et ses paquets OS avant toute autorisation : pas de faux vert.
Sources : https://github.com/n8n-io/n8n/blob/n8n%403.7.1/docker/docker-bake.hcl ; https://github.com/n8n-io/n8n/blob/n8n%403.7.1/docker/images/n8n-base/Dockerfile ; https://trivy.dev/docs/latest/guide/scanner/vulnerability/ .
