# J10 — saturation, indépendance et reprise des services privés (CI uniquement)

Baseline #54 fusionnée : `322c1f5fb552284f0844f936e3be18aa8cfb8ec9`.
Six workflows PR PASS, 190 tests, huit exécutions natives conjointes
avec deux credentials chiffrées, Sonar Quality Gate et revue de code
Codex exacte sans constat. Certification push #54 6/6 PASS : run 50811148414 / job 156809323434,
J02 50811148214 / job 156809322262 (restauration chiffrée, ACL/NOLOGIN).

## Recette proposée

Conserver tous les contrôles #51–#54. Après l'orchestration conjointe,
seulement dans le clone CI jetable, la limite synthétique est 2,
une réservation synthétique existe, mode simulation, zéro soumission,
stop temporairement inactif. Le peer non-root et RO est lancé depuis
l'identité exacte de l'archive de revue déjà scannée, sans pull, sans
port publié, uniquement réseau app interne (deux services inventoriés).
Deux CAs distinctes, credentials distinctes sur stdin, noms et ports
fixes, aucun secret dans les arguments ou logs.

- Pour chacun des deux services : quatre handshakes TLS vérifiés ouverts
  simultanément sans envoyer une requête, cinquième handshake fermé/reset
  (certificat invalide, timeout ou connexion refusée ne valent pas preuve).
  Pendant cette saturation, requête exacte acceptée par l'autre service
  avec sa propre CA et son propre credential. Nouveau refus du cinquième
  puis fermeture des quatre sockets et récupération vérifiée. Deux cycles
  par service, retour 200/JSON exact après décharge.
- Contention de revue : quatre connexions TLS déjà établies, envoi
  synchronisé de POST sans corps ; trois vagues bornées maximum. Exiger
  au moins un 200 REVIEW_ONLY exact et un 429 review_busy exact, aucun
  autre code ni payload, reprise 200 après chaque vague. Pas de réussite
  par simple absence d'erreur, et pas de retry sur résultat HTTP inattendu.
- Contrôler réponses (cache interdit, en-têtes, corps borné lu jusqu'à EOF
  après headers, longueur exacte et JSON typés ; surplus, troncature,
  timeout et framing ambigu refusés),
  empreintes métier, état et inventaire réseau avant/après ; nettoyage du
  peer de test étiqueté, limite 1 et stop restaurés même en cas d'échec.
  Zéro nouvelle réservation ou soumission.
- Journal de preuve : compteurs de refus de saturation, de réponses 200
  et 429 et durée maximale observée des POST en contention. Ces chiffres
  concernent le clone CI seulement ; ni SLA ni benchmark de production.

## Validation et limites

Premier head #55 : six workflows PR PASS, 197 tests, Sonar Quality Gate
PASS, run 50811832395 / job 156811655960 : quatre refus par service,
1 réponse 200 / 3 réponses 429, maximum POST 45 ms dans le clone.
Un P2 Codex a signalé que HTTPResponse.read() masque le surplus de corps
après Content-Length. Le correctif lit directement le flux tamponné après
les en-têtes, borné à longueur + 1, jusqu'à EOF si longueur exacte ;
framing ambigu, surplus, troncature ou absence de fermeture échouent.
37 tests locaux ciblés PASS (34 précédents + 3 régressions avec le vrai
parseur HTTPResponse), compilation Python.
Le test local TLS utilise les vraies bibliothèques de listener et de
génération avec backend fictif et temporisation synthétique : refus du
cinquième, indépendance, reprise et verrou 429 prouvés pour ce test
uniquement. Le clone Docker/PostgreSQL exact doit encore reproduire
ces preuves. La qualification de restauration du transport sur VPS,
la persistance privée des brouillons, la qualification des sources,
le stockage, la couverture Sonar et la revue spécialisée restent à
traiter. Aucun fichier runtime, profil ou site VPS modifié ; aucune
publication WF01, aucune soumission, automatisation ChatGPT préservée.
