# État du projet et cycle de vie du portefeuille

Dernière revue : 21 décembre 2026.

**État vérifié : pilote technique sur VPS, mode simulation, arrêt d'urgence actif.** Aucun envoi réel depuis CareerOps, aucun connecteur réel activé. Cette page ne constitue ni une autorisation de production ni un changement de configuration.

## Dernière qualification GitHub — 21 décembre 2026

**#50 fusionnée et certifiée** : main `ed060a9f41441f2ed778d28971c4c4dc9886881c`,
CI post-fusion 6/6 PASS, image review minimale scannée et smoke réel,
rendu PDF/message synthétique. Les deux P2 Codex ont été traités avant fusion.

**#51 fusionnée et certifiée** : head qualifié
`10892e3bbc2bd6f6ceff52656a6ee54249def1cc`, main
`eb8fa8950d084da2c86db361a9b390dd82b848d0`. Six workflows PR PASS
et six workflows push PASS, Quality Gate Sonar PASS, 0 nouveau problème
ou hotspot ; couverture nouvelle Sonar affichée 0,0 % (pas de mesure
instrumentée de la recette). Revue de code Codex exacte sans constat,
3/3 fils résolus. Revue spécialisée sécurité indisponible : qualification
alternative documentée, autorisée, sans contournement. Proof PR :
https://github.com/BALLOPROTEL/CareerOps/pull/51#issuecomment-7907119658.
Push Review image 50766603607 : image exacte
`sha256:b084511902b8a440aabc07bac7ca2ba4bbb7edc5e66e5242b3368ea91926a7f0`,
scan, smoke, réseau interne, TLS PostgreSQL, ACL/HBA, dix cas HTTPS,
review-only exact sans écriture métier ou réservation créée, quota
synthétique et stop restauré. Push J02 50766603621 : n8n réel vers
harnais de statut et de revue, restauration chiffrée, ACL et NOLOGIN PASS.
Aucune activation VPS.

**#52 fusionnée et certifiée** : head qualifié
`2968375cd1b2961f8605e678bd2ca6009e65b696`, main
`48ed5e0c1fd4056a926c1533fe4d87cc5f876f6b`. Six workflows PR PASS
(173 tests unitaires), six workflows push PASS, Quality Gate Sonar PASS,
0 nouveau problème/accepté/hotspot, deux fils corrigés puis résolus,
couverture Sonar 0,0 % non instrumentée. Revue de code Codex exacte sans
constat, revue spécialisée indisponible (réserve maintenue).
Preuve pré-fusion : https://github.com/BALLOPROTEL/CareerOps/pull/52#issuecomment-7907901886.
Push Review image 50772041265 / job 156676878580 : image exacte
`sha256:9b0c0af69fc73a53f4ef65a6c9965792f2769eae6661e35419ba94e8bc4b8dd6`,
six cas n8n natifs, dix sondes HTTPS, credential chiffrée, workflow
inactif, refus TLS, agrégat exact, aucune écriture métier ou soumission,
stop restauré. Push J02 50772041320 / job 156676878574 : restauration
chiffrée, ACL et NOLOGIN PASS.

**#53 fusionnée et certifiée** : head qualifié
`fedb31e8c291e533d92e6ce6b1a4e9d031814e21`, main
`fd60b3000357a803d7e3591898ef5c11f232ef8a`. Six workflows PR PASS
(180 tests), six workflows push PASS, Quality Gate Sonar PASS, 0 nouveau
problème/accepté/hotspot, un fil résolu après correction, couverture
Sonar 0,0 % non instrumentée. Revue code Codex exacte sans constat,
revue spécialisée indisponible (réserve maintenue).
Preuve pré-fusion : https://github.com/BALLOPROTEL/CareerOps/pull/53#issuecomment-7908400042.
Push Review image 50775563347 / job 156688718865 : archives exactes
review `sha256:b2b39f0c4b6605260a1edf79a04ad2766d14079d24d0b2277b7fe9b0325b89d7`
et bridge `sha256:bc4d2de7bb70bac39da0c6ecc895d8dffffb2ae9c952a4e185c3b1649feec103`,
scans/smoke, six n8n natifs distincts, deux refus HBA croisés avec bons
secrets, cohabitation des deux services, jetons et CAs séparés, absence
d'écriture métier ou soumission. Push J02 50775563180 / job
156688719675 : restauration chiffrée, ACL et NOLOGIN PASS.
Aucune activation VPS.

**#54 fusionnée et certifiée** : head qualifié `52f555e58f890770ed84be77e07219bf861cb637`,
main `322c1f5fb552284f0844f936e3be18aa8cfb8ec9`. Six workflows PR PASS
(190 tests), Sonar Quality Gate PASS (0 nouveau problème/accepté/hotspot,
couverture 0,0 % non instrumentée), revue code Codex exacte sans constat,
aucun fil ouvert ; revue spécialisée indisponible (réserve maintenue).
Preuve pré-fusion : https://github.com/BALLOPROTEL/CareerOps/pull/54#issuecomment-7913579610.
Review image 50808725677 / job 156801049199 : images exactes scannées,
six cas n8n natifs et dix HTTPS, cohabitation, huit nouveaux scénarios n8n
conjoints PASS, deux credentials chiffrées, workflow manuel inactif,
quota et arrêt restaurés, aucune écriture métier ou nouvelle réservation/
soumission. J02 50808725707 : restauration chiffrée, ACL et NOLOGIN PASS.
Certification push 6/6 PASS : Review image 50811148414 / job 156809323434,
huit cas natifs conjoints, deux archives exactes scannées et smoke-testées,
HBA croisés et zéro soumission. J02 push 50811148214 / job 156809322262 :
restauration chiffrée, ACL et NOLOGIN PASS. Aucun déploiement VPS.

**Tranche candidate suivante (CI uniquement)** : qualification bornée de
charge/saturation des deux images exactes dans le clone, quatre handshakes
TLS vérifiés par service, refus du cinquième, indépendance de l'autre
service, récupération des slots et contention de génération 200/429,
empreintes métier et contrôles inchangés aux bornes du test. Premier head #55 : 6/6 CI PR, 197 tests, Quality Gate PASS ;
run 50811832395 / job 156811655960 : 4 refus de saturation par service,
1 réponse 200 / 3 réponses 429, maximum POST 45 ms dans clone, reprise
et zéro écriture métier ou soumission. Un P2 Codex a révélé que la lecture
HTTPResponse.read() masque les octets après Content-Length. Correction :
lecture bornée du flux après headers jusqu'à EOF (Connection: close exigé),
refus surplus/troncature/timeout/framing ambigu ; 37/37 tests ciblés PASS
(3 régressions supplémentaires sur le véritable parseur HTTPResponse).
Nouvelle CI Docker et revue exactes nécessaires. Voir
`docs/j10-joint-load.md`. Aucun changement au CV V3 approuvé, au pilote,
ni à l'automatisation ChatGPT ; dernière preuve VPS opérateur ci-dessous.

## Dernière preuve opérateur — 20 décembre 2026

**Raccordement privé n8n #41 et septième sauvegarde externe : PASS.** Main
`f9f348363df8d5fbe91d3270b41e978d1f67e306`, CI post-fusion 6/6 PASS.
Le pont privé TLS/HTTPS conteneurisé est actif, identité SQL dédiée au
moindre privilège, réseaux internes distincts, aucun port publié. La
qualification opérateur de la credential n8n (chiffrée, refus token/CA) et
la recette Compose restaurée isolée sont PASS. n8n métier raccordé, WF01
importé **non publié**, exécution manuelle bloquée par l'arrêt d'urgence.
WF00, PostgreSQL, dashboard #39, profil V3, données métier et accès privés
préservés. Septième copie externe chiffrée `careerops-20261220T123523Z.age`
vérifiée et restaurée ; V3, WF00/WF01, projet et credential chiffrée exacts,
deux lecteurs restaurés NOLOGIN, refus SQLSTATE 42501, déchiffrement natif
exact du credential dans le clone sans route/CA vers le pont, export tmpfs
supprimé, service clone jamais démarré, clone détruit. Contrôles live
avant/après PASS. La restauration du transport privé reste à reprovisionner
et requalifier séparément. Réserves cloud-init, rotation TLS, couverture
Sonar et revue Codex Security indépendante indisponible maintenues ;
qualification de sécurité alternative #41 documentée, pas de substitution
à un résultat Codex absent. Simulation, stop actif, zéro envoi CareerOps,
automatisation ChatGPT préservée. Aucun connecteur externe autorisé.

**#42 fusionnée et certifiée** : main `90df07edd97ecb3658c7d321b304c792600aac03`,
CI PR et post-fusion 5/5 PASS, 113 tests unitaires, revue de code Codex
orientée sécurité sans findings, Sonar Quality Gate PASS (couverture
non instrumentée). Recette réelle n8n/HTTPS/SQL → harnais Python de revue
sur fixtures approuvées, PDF/message, aucun effet métier, vingt dossiers,
quota et restauration chiffrée PASS. Aucun déploiement VPS.

**#43 fusionnée et certifiée** : main `7c5741eaf053d9eb171cd272eb9ccd17e4ca615e`,
CI PR et post-fusion 5/5 PASS, 122 tests unitaires. Les deux observations P2 ont été
corrigées et clôturées après tests de requêtes brutes et nouvelle revue
Codex sans finding ; Sonar Quality Gate PASS (couverture non instrumentée).
Recette n8n jetable réelle : POST HTTPS privé vers le moteur Python,
agrégat exact, PDF/message fictifs, zéro écriture et zéro envoi, refus du
token de statut, stop/quota et TLS invalides. Les mêmes preuves J02,
y compris la restauration chiffrée, sont PASS sur ce SHA après fusion.
Aucun déploiement VPS ni modification de WF01.

**#44 fusionnée** : main `f11c4a157a82665986c0d83d4fc128ef5255d4c2`,
CI PR 5/5 PASS, 122 tests unitaires, revue Codex du head corrigé sans
finding et Sonar Quality Gate PASS (couverture non instrumentée).
Identité SQL de composition distincte NOLOGIN, trois fonctions sans
argument liées au tenant qualifié, aucune appartenance ni accès aux
tables, aucun élargissement des lecteurs existants. Correction du SQLSTATE
42809 par CASE sur les types d'objets (provision et restauration), refus
réel de lecture d'une séquence, refus inter-tenant, restauration ACL,
n8n HTTPS → moteur de revue privé et zéro écriture/envoi : PASS.
CI post-fusion 5/5 PASS, y compris preuve PostgreSQL réelle et restauration
ACL. Aucun déploiement VPS.

**#45 fusionnée** : main `afb448a3c16dc108454024d2abfb75bbd3703a06`,
CI PR 6/6 PASS, 128 tests unitaires, revue de code Codex du head exact
`cf93433cf107039be716967d277b2feab3cb03e3` sans finding, Sonar Quality
Gate PASS (couverture non instrumentée). Adaptateur Python de composition
au moindre privilège : trois projections SQL fixes, connexion TLS
verify-full, source CI /32, transaction READ COMMITTED en lecture seule,
rollback et fermeture systématiques. LOGIN SCRAM exclusivement synthétique
dans CI, refus ACL/nom/CA/DB/mot de passe, changement de stop vu entre
lectures, n8n réel → adaptateur → PostgreSQL → agrégat de revue sans
écriture/envoi, restauration NOLOGIN : preuves J02 PASS. CI post-fusion
6/6 PASS, preuves J02 réelles et restauration NOLOGIN confirmées.
Aucune activation VPS.

**J10 — PR #46 (fusionnée et certifiée)** : bibliothèque d'écoute
HTTPS privée de composition, TLS 1.2+, quatre workers bornés, une génération
simultanée, jeton et identité TLS séparés du pont de statut. Première
CI : 4/5 PASS, J02 réel PASS, test du refus clair trop strict (attendait
EOF, OpenSSL renvoyait une alerte TLS fatale valide). Correction du test
seulement, sans modification serveur : POST clair authentifié, fermeture/reset
ou alerte fatale exacte suivie de fermeture/reset, vérification de la reprise
HTTPS et absence d'accès SQL. Head corrigé
`dafc461622ca96308d4b7e1b8e8c2fe81828c3df` : 134/134 tests unitaires,
5/5 CI PR PASS ; run J02 `50668868387` confirme LOGIN SQL CI, TLS source
exacte, ACL, n8n réel, refus du token de statut et de la CA de revue absente,
stop/quota, zéro écriture/envoi et restauration chiffrée. Revue code Codex
du head exact sans signalement ni fil ouvert ; Quality Gate Sonar PASS,
couverture non instrumentée ; revue sécurité Codex indépendante toujours
réservée. Fusion squash `4b25f9060d023d0254c15aadc72d7f1a9a364df8`.
CI post-fusion 5/5 PASS, J02 run 50669606809 : preuves n8n réel,
refus TLS et ACL, restauration NOLOGIN et données intactes. Aucune activation VPS.

**#47 fusionnée** : main `cd1531c8b5b40a4ba3d3b614407060179a416bc2`,
head exact `7cf830a96321ac83240b95875b456620d4a62e09`, CI PR 5/5 PASS,
145/145 tests unitaires, revue code Codex sans finding ni fil ouvert,
Quality Gate Sonar PASS (couverture non instrumentée). J02 run
`50669728983` : n8n réel -> HTTPS -> instantané digest-qualified,
agrégat exact, expiration refusée et reprise synthétique, TLS/ACL/stop/quota,
zéro écriture/envoi, restauration NOLOGIN PASS. Admission hors ligne :
2 Mio, 500 offres, observation UTC, fenêtre initiale 24 h, recontrôle
avant SQL et après rendu. Aucun catalogue réel activé, ni déploiement VPS.
CI post-fusion 5/5 PASS, J02 run 50670654301 : preuve réelle
n8n/HTTPS/SQL, expiration, zéro écriture et restauration NOLOGIN.

**#48 fusionnée** : main `f3cc6a4c887a9360e1089b55201b770d45402d43`,
head exact `ea4f829c77a39a0b434e27b60dcd59362e4ba78a`, CI PR 5/5 PASS,
153/153 tests unitaires, revue code Codex sans finding ni fil ouvert,
Quality Gate Sonar PASS (couverture non instrumentée), J02 run
`50671140599` : n8n réel -> HTTPS -> instantané opérateur approuvé,
refus indépendant de la vérification source expirée alors que le lot
est frais, refus du lot périmé, zéro écriture/envoi, restauration NOLOGIN.
Aucune activation VPS. CI post-fusion 5/5 PASS, J02 run 50690653187 :
n8n réel, admission et expirations distinctes, restauration NOLOGIN.

**#49 fusionnée** : main `fb0d719b51e10b3d277ab2ea78c7c3d76b60fc07`,
head exact `ab141741d48b9e3fa618bd693437ac9000b152fc`, CI PR 5/5 PASS,
163/163 tests unitaires, revue code Codex sans finding ni fil ouvert,
Quality Gate Sonar PASS (couverture non instrumentée). J02 run 50691167527 :
source SQL TLS réelle et source inattendue refusée, n8n réel, expirations,
stop/quota, zéro écriture/envoi, restauration NOLOGIN PASS.
Entrypoint privé non-root, montages et fichiers exacts RO, trois périmètres
distincts, admission avant SQL/listener, identité/source vérifiées,
erreur générique. CI post-fusion 5/5 PASS, J02 run 50692047139 :
source TLS exacte, n8n réel, refus expirations, restauration chiffrée
NOLOGIN ; aucun déploiement.

**Tranche suivante proposée** : image privée de composition (base digest,
paquets ReportLab/polices/psycopg2, contexte minimal, UID/GID 10002),
scan archive exact HIGH/CRITICAL, smoke CI avec montages réels et
réseaux internes, génération PDF/message synthétique sans SQL ni réseau
externe, refus runtime et approbation. Rendu PDF local et régression
Python PASS ; première CI #50 6/6 PASS, construction Docker/scan/rendu
réel (run 50692798971), mais deux P2 Codex : montage input manquant dans
un test négatif et rapport Trivy non conservé. Corrections ciblées,
nouvelle CI/revue exigées ; pas de fusion anticipée.
Voir `docs/j10-review-image.md`. L'intégration de cette image exacte à
PostgreSQL et n8n isolés, charge, stockage privé et déploiement restent
non qualifiés. Statut CV V3, simulation, arrêt actif, WF01 non publié,
zéro envoi et automation ChatGPT inchangés.

## Référence opérationnelle et travaux en cours

- Infrastructure n8n/PostgreSQL sur VPS, accès privé, sauvegardes chiffrées et copies externes. Schéma métier 004 déployé. Les versions documentaires approuvées sont conservées ; restauration isolée de la sauvegarde V2 validée le 18 décembre 2026, puis nettoyage et readiness OK. V3 importée, sauvegarde externe vérifiée et restaurée dans un projet isolé le 18 décembre 2026 ; nettoyage et readiness OK.
- Baseline déployée : `32a62650af363b12c636d43ba44c45923f3ecce3`. Revue opérateur : readiness OK, arrêt d'urgence actif, zéro envoi. Aucun secret ou détail candidat ici.
- PR #17 : moteur documentaire V2.3, 5/5 workflows réussis au commit `5f9d177`. Génération privée de trois variantes d'une page avec texte extractible, 18 faits chacune et polices incorporées Unicode validée par l'opérateur ; revue visuelle et comparative V2.3 réalisée : structure graphique V2.3 explicitement validée par le propriétaire le 18 décembre. Corrections rédactionnelles (articles, accroche et message) au commit `5b9a464`, CI 5/5 PASS, fusion dans main `32fbdec`, CI push 5/5 PASS ; recette privée du rendu corrigé sur le profil V2 approuvé réalisée le 18 décembre : trois PDF A4 d'une page, empreintes SHA-256 concordantes, texte extractible, polices Unicode incorporées, revue visuelle des trois rendus et lecture des trois messages fictifs PASS. Qualification documentaire en simulation ; aucun envoi.
- PR #18 : parcours PDF/registre en simulation, 4/4 workflows réussis au commit `92ea822` ; branche resynchronisée sur les corrections J04 au commit `99d1ee8`, requalification 4/4 PASS, fusion `ea7920e` et CI push 4/4 PASS. Les transports Google sont factices ; workflows n8n et connecteurs réels non certifiés.
- PR #14 et #16 : intégrées à main (`d6d688b`, `5c4f85f`), adaptateurs navigateur et secours en simulation uniquement ; CI de #14 après fusion 5/5 PASS, CI post-fusion #16 5/5 PASS ; intégration locale Chromium 7/7 tests ; qualification des accès et fournisseurs réels restante. Aucune soumission externe.
- PR #21 : socle de suivi recruteurs local, fusion `0886bff` et CI push 4/4 PASS ; persistance et intégration réelle restantes. PR #23 : socle de pilotage agrégé en lecture seule, fusion `1184166` et CI push 4/4 PASS (55 tests unitaires). PR #25 : première recette de volume J10 sur 20 dossiers fictifs, CI 4/4 PASS au commit `cbebb07`, deux fenêtres de quota modélisées, rollback, idempotence, pagination, arrêt d'urgence et restauration chiffrée validés ; ne vaut pas qualification n8n complète ni autorisation de mise en service. Branche resynchronisée au commit `529d571`, requalification 4/4 PASS, fusion `0930316`, CI push 4/4 PASS. PR #26 : 5/5 workflows PASS au commit `a6984ae`, dont le run n8n réel isolé `50294308552` : six cas de garde fictifs PASS, sans réseau ni connecteur ; fusion `1c152a3`, CI push 5/5 PASS. PR #27 : frontière HTTP de lecture authentifiée et recette du runtime n8n relié au SQL fictif, 5/5 tests HTTP locaux et 60/60 tests unitaires CI PASS ; CI branche 4/4 PASS, fusion `582d221`, CI push 4/4 PASS, run `50298889844` : stop, review-only sans réservation, token invalidé et quota bloqué ; restauration AGE PASS. Aucun service runtime ou workflow métier activé sur VPS.

- PR #28 : adaptateur DB-API dédié en lecture seule et fonction SQL à tenant fixe dans la recette isolée. 65 tests unitaires, CI branche 5/5 PASS puis fusion `457e0a8` et CI push 5/5 PASS ; run `50304651158` confirme les droits minimaux, quatre cas n8n et restauration chiffrée. Aucun déploiement VPS.

## Révision main certifiée et recette opérateur

Main code certifiée : `3de05a964944e430cb7ce45a3f5af83bf000ba3e` (PR #38, 6/6 workflows push PASS : CI, J04 PDF, Image security, J06 Browser, J02 PostgreSQL, Infrastructure CI ; recette de sauvegarde post-déploiement distincte et non qualifiée). Dernière révision récupérée sans déploiement par l'opérateur : `9e3e25461366dc88ef2538c85b6b5bd0bd1914e4` (PR #29). Recette opérateur du 18 décembre 2026 : PASS, récupération exacte de ce SHA sans checkout ni redémarrage ; HEAD déployé inchangé (`32a62650af363b12c636d43ba44c45923f3ecce3`). Readiness OK ; contrôle en lecture seule du schéma 004, V1/V2 approuvées, 26 faits éligibles et deux exclus, permissions, arrêt actif, compteur d'envoi nul et WF00. Empreintes du profil V2 et de la sauvegarde externe conservées. Nouvelle génération privée de trois CV corrigés (18 faits chacun) ; empreintes des trois PDF reçus identiques à celles du journal opérateur, rendu visuel et messages fictifs revus. Preuve opérateur reçue pour #19 ; ce résultat ne vaut pas déploiement ni autorisation de production. Les données privées restent hors Git. Le propriétaire a validé le 18 décembre la nouvelle formulation de maturité pour une version documentaire V3 ; le journal opérateur confirme son import transactionnel, V1/V2 conservées, 28 faits dont 26 éligibles et deux exclus, sauvegarde chiffrée hors VPS vérifiée, WF00, readiness et arrêt actif. Trois CV privés d’une page de revue V2.3 générés sur V3, empreintes et contenu vérifiés ; zéro envoi. La restauration isolée V3 est qualifiée : empreintes V2/V3 et sauvegardes externes conformes, versions V1/V2/V3 et exclusions préservées, tables métier identiques, arrêt actif, WF00, zéro envoi, n8n restauré non démarré ; nettoyage puis readiness OK. Photographie locale des six indicateurs réels du VPS et rendu navigateur confirmés, sans connexion live au serveur. Aucun checkout ni déploiement.

**Recette opérateur J09 — staging hôte du 18 décembre 2026 : PASS après réconciliation.** Révision #31 installée sous /opt/careerops-dashboard (sans checkout de la baseline métier). Le premier staging s'est arrêté avant installation des dépendances ; cause précise non établie. Empreinte du script conservé vérifiée, plan APT contrôlé : uniquement libpq5 et python3-psycopg2 2.9.9, aucune mise à niveau ni suppression, redémarrage d'unattended-upgrades différé. Script qualifié repris sans modification sur VPS : unité chargée inactive et désactivée, compte non interactif, aucune credential, rôle lecteur absent, TLS/HBA inchangés, readiness OK, V3 approuvée, simulation et arrêt actif, zéro envoi, aucun workflow métier activé. Réserve cloud-init maintenue ; aucun redémarrage VPS. L'accès connecté au dashboard, le transport vérifié, les privilèges du lecteur et la restauration après provisionnement restent à qualifier. Le statut CV V3 (« pilote technique sur VPS, en simulation ») reste fidèle ; aucune nouvelle modification du profil approuvé requise.

**Recette opérateur J09 — transport sécurisé isolé du 19 décembre 2026 : PASS.** Sauvegarde V3 externe vérifiée puis restaurée dans un projet Docker isolé, sans publication et sans démarrage de n8n. Données métier identiques ; CA/certificat temporaires, TLS rechargé avant insertion des cinq règles HBA spécifiques ; règles existantes intactes, rechargement observé. Lecteur provisionné NOLOGIN, refus locaux effectifs avant et après LOGIN, SCRAM natif vérifié, TLS verify-full, refus des autres bases, du mauvais nom/mot de passe et du transport non chiffré, droits minimaux et lecture seule. Dashboard authentifié local : 401/200/405/404 qualifiés. Retour arrière et neutralisation du LOGIN PASS ; volumes/réseaux clone supprimés, empreintes et données métier VPS intactes, unité privée inactive, readiness OK, arrêt actif, zéro envoi. Le service métier demeure sous la baseline historique ; aucun TLS/HBA ni rôle lecteur activé sur la base métier. Prochaine tranche : provisionnement privé sur VPS, sauvegarde externe post-provisionnement et restauration des ACL avec le script qualifié avant démarrage du service, puis recette opérateur via tunnel SSH. Réserve cloud-init maintenue ; statut CV V3 toujours fidèle.

**Recette opérateur J09 — lecteur VPS NOLOGIN et sauvegarde/restauration des ACL du 19 décembre 2026 : PASS.** Empreinte de l'outil de restauration vérifiée sur les octets exacts de la révision qualifiée ; le premier script de contrôle avait refusé une empreinte calculée sur une copie avec fin de fichier différente, avant toute écriture. Rôle dédié et fonction liée au tenant provisionnés sans LOGIN ni secret, sans appartenance, droits minimaux confirmés. Sauvegarde chiffrée standard post-provisionnement avec reprise et readiness n8n, copie externe vérifiée puis restauration isolée avec l'outil qualifié : ACL et données V3 identiques, rôle encore NOLOGIN, aucun démarrage n8n dans le clone ; nettoyage complet. VPS : baseline inchangée, simulation, arrêt actif, zéro envoi, TLS/HBA inchangés, dashboard inactif. Démarrage privé et recette via tunnel SSH restent à qualifier. Statut CV V3 inchangé.

**Recette opérateur J09 — dashboard VPS réel du 19 décembre 2026 : PASS technique.** Activation du seul module Python correctif #35 (main `73e9731bf33ff9501a2f52f6c411a3c4627ff837`, CI push 4/4 PASS), baseline métier historique inchangée. Après un premier rollback validé et une recette fictive arrêtée par systemd avant exécution Python, la sonde opérateur a vérifié l'ACL réservée au compte du service et le montage en lecture seule ; le module corrigé a ensuite passé une recette réelle systemd avec valeurs publiques fictives et LoadCredential. CA dédiée, TLS PostgreSQL, cinq règles HBA spécifiques, SCRAM natif, refus hors périmètre et privilèges minimaux vérifiés. Service systemd privé actif sur loopback, authentification HTTP réelle vérifiée (GET 200 et POST 405), aucune publication ; état V3 et données métier inchangés, readiness n8n OK, WF00, simulation, arrêt d'urgence actif, zéro envoi. Unité volontairement désactivée au démarrage, preuve de rollback et sauvegardes externes conservées. Certificat expire le 19 mars 2027, prévoir rotation qualifiée avant cette date ; recette navigateur par tunnel SSH confirmée par le propriétaire le 19 décembre (captures Windows, URL loopback, rendu visuel accepté, données réelles : simulation, arrêt actif, 0/10 réservations, zéro envoi, métriques non mesurées). Réserve cloud-init et métriques/alertes durables maintenues. Statut CV V3 fidèle ; aucun changement automatique du portefeuille.

## Bilan J00–J10 (qualification, pas mise en production)

| Lot | État vérifié / réserve |
|---|---|
| J00 | Cadrage et architecture validés ; gouvernance de la bascule maintenue. |
| J01 | VPS privé, readiness, sauvegarde externe restaurée ; réserves image préversion, egress et qualification réelle maintenues. |
| J02 | Schéma 004 et profils versionnés, restauration V2 vérifiée ; V3 approuvée, copie externe et restauration V3 vérifiées ; arrêt actif. |
| J03 | Qualification et déduplication sur fixtures ; sources réelles à autoriser et vérifier. |
| J04 | Baseline V2.3 corrigée et fusionnée ; recette sur profil V2 privé et revue visuelle des trois CV PASS ; V3 approuvée et trois nouvelles variantes vérifiées. Qualification documentaire en simulation ; personnalisation sur offres réelles et preuves encore soumises à la gouvernance de la bascule. |
| J05 | Recette PDF/registre sur PostgreSQL fictif intégrée à main ; aucun OAuth ni envoi ; pont de statut n8n raccordé et restauré, orchestration d'écriture métier restante. |
| J06 | Playwright hors réseau intégré à main ; parcours réels autorisés et isolation VPS à qualifier. |
| J07 | Secours TinyFish simulé intégré à main ; budget durable et fournisseur non activés. |
| J08 | Réconciliation locale fictive intégrée à main ; persistance et intégration à réaliser. |
| J09 | Interface opérateur HTML privée, lecture seule et aperçus offline implémentés ; interface fusionnée #29, 5/5 workflows push PASS ; photographie réelle V3 du VPS rendue et revue sur navigateur. PR #30 fusionnée et certifiée 5/5 après fusion ; transport TLS et refus d’accès, parcours n8n, restauration des ACL sans LOGIN, quatre signalements SonarCloud et une revue de restauration corrigés. Préflight VPS lecture seule PASS (réseau interne sans port publié, rôle absent, TLS off, dépendance psycopg2 absente, service absent, port libre). Réserve : cloud-init.service, Network Stage, seul service système signalé en échec ; pas de changement réseau ni relance cloud-init. Staging hôte #31 PASS après réconciliation APT ; service installé, inactif et désactivé, aucune credential. Recette TLS/HBA/SCRAM/ACL/dashboard et rollback sur restauration V3 isolée PASS le 19 décembre. Provisionnement NOLOGIN sur VPS et sauvegarde externe/restauration des ACL et données V3 PASS le 19 décembre ; TLS/HBA inchangés et service inactif. Activation VPS réelle et tests TLS/HBA/SCRAM/ACL/systemd/HTTP PASS le 19 décembre après correctif #35 ; service actif en loopback, démarrage automatique désactivé. Recette navigateur Windows via tunnel SSH confirmée le 19 décembre ; actualisation privée qualifiée techniquement sur VPS le 19 décembre (PR #37, revue visuelle post-actualisation restante), rotation certificat et alertes/métriques durables restantes. |
| J10 | 20 dossiers fictifs, quota, rollback et restauration testés, fusion #25 (CI push 4/4 PASS) ; n8n isolé 6 cas PASS puis fusion #26 ; contrat HTTP de lecture et recette n8n/SQL intégrés sur main et certifiés CI (#27) ; adaptateur DB-API dédié qualifié en CI (#28), lecteur privé VPS qualifié avec sauvegarde/restauration des ACL sans LOGIN, transport TLS et dashboard privé actifs ; pont #41 raccordé et testé, septième sauvegarde/restauration qualifiée ; orchestration métier complète, bascule et mesures réelles restantes. Recette opérateur de récupération sans déploiement et contrôle des documents PASS. |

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





**J09 — évolution actualisation privée :** horodatage de lecture PostgreSQL, actualisation immédiate et automatique facultative à intervalle fixe de 30 secondes, deux routes GET exactes authentifiées et aucune écriture. Tests sur données fictives et 5/5 CI PR/push PASS. Le journal opérateur du 19 décembre confirme la mise à jour du seul module web qualifié, sondes HTTP anciennes/nouvelles PASS, empreintes privées et externes, TLS/HBA, ACL, données V3, baseline et n8n inchangés ; simulation, arrêt actif, zéro envoi. Revue visuelle post-actualisation restante. J10 : pont n8n distinct et orchestration métier à qualifier ; maintien de la simulation, de l'arrêt d'urgence et de l'automatisation ChatGPT existante.


**J09 — pages métier privées (déployées, sauvegarde post-déploiement qualifiée) :** navigation, listes et compteurs bornés provenant des tables métier via projection SQL liée au tenant ; données personnelles documentaires, PDF et messages exclus, historique de simulation non confondu avec candidatures envoyées. Aucun accès aux tables ni changement de LOGIN ; nouvelle permission EXECUTE strictement ciblée, seulement après recette CI et sauvegarde/restauration isolée qualifiées. Activité n8n non mesurée, pont métier distinct restant. Statut CV V3 fidèle ; aucun changement automatique du profil approuvé, arrêt actif, mode simulation, zéro envoi, automatisation ChatGPT préservée.


**Recette opérateur 19/12/2026 — #38 :** recette isolée sur la copie externe post-lecteur PASS, fonctions/ACL minimales, quatre pages métier et données V3 identiques, n8n non démarré dans le clone. Déploiement privé #38 (3de05a964944e430cb7ce45a3f5af83bf000ba3e) PASS : cinq pages, HTTP authentifié, refus des écritures, seul EXECUTE de la projection ciblée ajouté, données, TLS/HBA, credentials, n8n et baseline métier inchangés, arrêt actif, zéro envoi. La sauvegarde post-déploiement n'est pas encore qualifiée : le 19 décembre, son préflight a échoué sur un délai d'attente HTTP lors d'une sonde de refus d'authentification, avant le démarrage de la sauvegarde. Empreintes des profils, des trois anciennes copies externes et des modules déployés vérifiées. La disponibilité HTTP reste à recontrôler ; le serveur séquentiel peut être bloqué par une connexion inactive (reproduit localement, cause VPS non confirmée). Correctif proposé : quatre travailleurs au maximum, saturation refusée avant SQL ; aucun changement d'authentification, ACL, TLS, mode ou workflow. L'outil de recette opérateur V2 précise les sondes HTTP et réutilise les blobs vérifiés pour la restauration isolée. Aucun déploiement du correctif ni clôture J09/J10 avant CI et recette opérateur. Statut CV V3 inchangé : pilote technique sur VPS, en simulation.


**J09 — preuves opérateur complémentaires 19/12/2026 :** sauvegarde externe post-#38 et restauration isolée PASS, 184 sondes HTTP conformes (70 ms maximum observé), V3 et deux fonctions/ACL restaurées à l'identique, lecteur NOLOGIN, aucun démarrage n8n dans le clone, nettoyage complet. PR #39 fusionnée (408af8ec23b359d5095afc0f17a0cba558425b1e), CI PR et push 4/4 PASS, Quality Gate PASS (couverture Sonar du nouveau code 0 %, instrumentation réservée), revue Codex sans findings. Déploiement du seul module HTTP et marqueur #39 PASS selon journal opérateur : 138 sondes conformes, 70 ms maximum observé, connexion inactive non bloquante, saturation refusée, reprise 401/200 ; quatre copies externes, V3, ACL/TLS/HBA, credentials, n8n/WF00, baseline, mode simulation, arrêt actif et zéro envoi inchangés. Recette navigateur post-mise à jour à confirmer ; métriques durables/alertes et réserve cloud-init ouvertes. Aucune modification du CV V3 approuvé.

**J10 — tranche proposée :** identité SQL distincte NOLOGIN pour le pont n8n et transport HTTPS borné, tests sur réseau interne et tenant fictif, preuve de restauration du lecteur désactivé. Pas de déploiement ou d'activation métier ; qualification CI et recette opérateur distinctes requises. L'automatisation ChatGPT existante est conservée.


**J10 — preuve opérateur 19/12/2026 :** #40 fusionnée, main `ce9fa39`, CI push 5/5 PASS ; restauration isolée V3/NOLOGIN et ACL/TLS PostgreSQL/SCRAM validées. HTTPS depuis hôte PASS, depuis n8n vers passerelle hôte ETIMEDOUT (aucune requête HTTP observée). Recette synthétique pair-à-pair sur réseau interne PASS : HTTPS 200, mauvais nom/CA refusés, workflow n8n importé/exécuté, `CAREEROPS_GATE_BLOCKED` attendu. Nettoyage et empreintes live/externe identiques : quatre sauvegardes, V3, dashboard #39, WF00, simulation, stop actif, zéro envoi. Nouvelle image lecteur dédiée candidate (deux réseaux internes, non-root, secrets RO, ports non publiés) à qualifier par CI, scan, puis vraie recette SQL dans clone. Statut CV « CareerOps AI (pilote technique sur VPS, en simulation) » inchangé ; automation ChatGPT conservée, aucun déploiement du pont, réserve J10 ouverte.
