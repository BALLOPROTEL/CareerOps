# J10 — n8n natif, deux credentials, orchestration conjointe (CI uniquement)

Baseline #53 fusionnée et certifiée : `fd60b3000357a803d7e3591898ef5c11f232ef8a`.
CI PR et push 6/6 PASS, 180 tests, QG Sonar PASS (couverture 0,0 %
non instrumentée), revue code Codex sans constat, revue Security
indisponible. Les deux images exactes cohabitent en clone avec
identités PostgreSQL/SCRAM et HTTP indépendantes, HBA croisés,
CAs séparées, aucun port publié ni écriture métier ou soumission.

## Recette proposée

Conserver intégralement les dix sondes HTTPS, les six n8n natifs et
les preuves de cohabitation #53 avant de lancer les huit cas conjoints.
Chaque cas démarre n8n du digest Compose vérifié, neuf, non-root,
FS RO, tmpfs SQLite/cache, uniquement réseau app interne vérifié
(deux services exacts), sans route par défaut, sans listener externe.
Bootstrap loopback stoppé avant stdin. Import natif de deux credentials
distincts type HTTP Header Auth, export chiffré sans secret clair,
workflow unique non publié, comparaison des noeuds, connexions,
settings et credentials avec le fixture, refus des flags de
contournement, aucun token inline. Suppression des fichiers de
fixture secrets, exécution manuelle CLI. Aucun noeud Code, webhook,
déclenchement automatique ou connecteur externe.

GET statut HTTPS authentifié (statut et JSON exacts), IF dynamique
simulation, stop désactivé, quota valide et restant, zéro soumission ;
seule branche vraie appelle POST review sans corps avec le second
credential. La revue conserve ses propres contrôles métier SQL ;
le statut n'autorise jamais une soumission. Un écart de réponse
ou un marqueur contradictoire échoue. Empreintes métier strictement
identiques autour de chaque scénario, arrêt et quota restaurés.

| Cas | Attendu |
|---|---|
| Stop actif, quota disponible | Statut exact, branche bloquée ; CA review absente |
| Autorisé, quota disponible | Statut exact puis revue seule agrégat exact, deux CAs |
| Auth statut refusée | Jetons croisés, 401 exact et branche bloquée, CA review absente |
| Auth revue refusée | Statut permis puis 401 revue exact |
| CA statut absente | Échec de vérification TLS avec seule CA revue |
| CA revue absente | Échec de vérification TLS avec seule CA statut |
| Quota épuisé | Statut exact, branche bloquée ; CA review absente |
| Stop restauré | Statut exact, branche bloquée ; CA review absente |

Les branches bloquées ne font pas confiance à la CA review : un
appel accidentel ne peut pas produire un succès de revue ; le graphe
exporté et le marqueur exact doivent aussi prouver la branche. Les
cas TLS exigent un diagnostic de vérification certificat (pas
timeout, connexion refusée ou erreur générique). La limite synthétique
du clone passe à 2 puis revient à 1, avec la réservation synthétique
existante de #52, sans nouvelle réservation invoquée par le harnais.

## Validation et limites

27 tests locaux ciblés PASS (17 régressions #52/#53 + 10 nouveaux :
graphe exact, prédicat en Node.js, tampering export, marqueurs, TLS,
bundles, restauration des contrôles et mutation refusée).
Compilation Python et syntaxe JavaScript PASS ; Docker non disponible
localement, CI intégrée réelle, Sonar et revue du head exact exigées.
Cette proposition n'est pas une preuve d'exécution ni un workflow
métier déployé. Aucun fichier runtime, service VPS, rôle de production
ni automation ChatGPT modifié. Dernier état opérateur du 20/12 :
simulation, stop actif, WF01 non publié, zéro envoi. Réserves de
couverture Sonar, revue spécialisée, persistance métier de revue,
charge, provenance/offres, stockage, restauration transport et
déploiement opérateur maintenues.
