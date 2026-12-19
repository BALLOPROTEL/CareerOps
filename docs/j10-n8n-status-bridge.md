# J10 — frontière HTTP de lecture et recette n8n/SQL

**Qualification CI uniquement**, pas un service déployé. La tranche HTTPS et identité distincte ci-dessous est proposée et doit passer la CI. Ce lot relie le gate n8n
déjà testé à l'état PostgreSQL réel d'un tenant fictif du projet isolé
`careerops-j02-ci`.

- Contrat `GET /v1/simulation-status` : authentification Bearer dédiée, tenant fixé
  par le fournisseur de dépôt de confiance, aucun paramètre de tenant ni corps.
  Le handler appelle le validateur J09 `read_dashboard` et expose exclusivement
  les six champs de contrôle SQL (mode, date de quota, stop, limite, réservations
  simulées, envois). Une lecture n'est pas une autorisation d'agir.
- Les états non valides et les erreurs du dépôt donnent 503 sans détail privé ;
  requêtes non authentifiées 401, chemins inconnus 404, opérations d'écriture
  refusées. Réponses non mises en cache. Pas de journalisation de requête.
- La CI utilise le runtime n8n épinglé, un réseau Docker interne dédié et jetable,
  un serveur HTTP de test lié à la passerelle du réseau, sans port publié. La
  lecture SQL utilise une vraie connexion psycopg2 avec un LOGIN de recette
  dédié, sans appartenance au rôle runtime, une transaction read-only bornée
  (5 s, verrou 2 s), une identité vérifiée et une fonction SQL sans argument
  dont le tenant fictif est fixé côté PostgreSQL. Aucun commit : rollback et
  fermeture systématiques. Les lectures des profils, les fonctions SQL
  paramétrables, les modifications de contrôle, réservations, changements de
  rôle et créations d'objets sont testés comme interdits avec ce LOGIN. Aucun socket Docker, mot de passe DB, profil ou connecteur
  n'est transmis au conteneur n8n. Le token aléatoire du test est contenu dans
  un workflow temporaire, non publié, puis détruit. HTTP en clair est limité à
  ce test isolé, sans donnée personnelle.
- Cas attendus : arrêt actif bloqué ; état simulation admissible retourne
  seulement REVIEW_ONLY, sans réserver ; token incorrect bloqué ; quota atteint
  bloqué ; compteur d'envoi zéro. Le seul changement de quota/stop est effectué
  par le harnais de recette sur ce tenant jetable, jamais sur le VPS.
- L'API est une fabrique de handler, pas un point d'entrée de production. Aucun
  changement de Compose, des migrations, des permissions, de la configuration
  du VPS ou de l'automatisation ChatGPT existante. Avant intégration sur le VPS :
  identité de service dédiée, réseau interne et egress restreints, transport
  sécurisé, gestion et rotation des secrets, provisionnement privé de l'identité et du wrapper à tenant fixe (aucune
  migration de production dans ce lot), qualification des droits et de la
  connexion réelle sur VPS, tests d'indisponibilité et de concurrence, recette
  opérateur. Les décisions et réservations doivent toujours être revalidées
  atomiquement en PostgreSQL ; le flux n8n ne peut pas autoriser lui-même un envoi.



## Tranche suivante — HTTPS et identité de lecture n8n distincte

Le service dashboard #39 est qualifié sur le VPS selon le journal opérateur du 19 décembre (138 sondes HTTP conformes, concurrence/saturation/reprise PASS, restauration externe #38 qualifiée, arrêt actif et zéro envoi). La prochaine intégration ne réutilise ni son mot de passe PostgreSQL ni son secret HTTP.

- Identité SQL `careerops_n8n_status_reader` provisionnée par un script additif NOLOGIN sans secret, sans appartenance, sur schéma 004 et tenant arrêté. Il vérifie la définition du wrapper existant `operator_simulation_status()` liée exactement au tenant, et accorde seulement CONNECT, USAGE et EXECUTE de ce wrapper. Aucun droit sur l'activité dashboard, les profils, les documents, les réservations ou les actions. Toute identité préexistante doit être réconciliée, jamais écrasée.
- `careerops/n8n_status_bridge.py` : connexion PostgreSQL TLS verify-full à rôle fixe, lecture seule et bornée, rollback et fermeture systématiques. Réponse JSON limitée à six champs. Le serveur HTTPS impose IPv4 privé/loopback, TLS 1.2 minimum et quatre workers (queue 8), y compris les handshakes. Saturation : fermeture sans lecture SQL. Pas de point d'entrée de déploiement, aucun port publié.
- La preuve CI remplace le pont HTTP synthétique par HTTPS sur un réseau Docker interne éphémère, certificat au nom dédié et CA distincte de celle de PostgreSQL. Le conteneur n8n ne reçoit que le certificat public de confiance et le token fictif éphémère, ni clé privée ni credential DB. Il doit bloquer mauvais nom, CA absente, mauvais token, stop actif et quota épuisé ; une simulation admissible autorise seulement REVIEW_ONLY, aucune réservation ou soumission. Les refus TLS doivent être constatés avant tout appel HTTP au handler.
- L'outil de restauration qualifie un rôle inerte supplémentaire sans LOGIN ni mot de passe. Les archives antérieures gardent ce rôle sans CONNECT ; seules les ACL explicites d'une archive contenant le grant sûr rétablissent CONNECT. Les tests de sauvegarde/restauration comparent les données et refusent les droits dashboard et privés.
- Avant déploiement sur le VPS : recette sur une copie isolée (données fictives, aucune exécution des workflows restaurés), topologie réseau dédiée, destination et egress restreints, credentials système privés/rotation, CA et règles HBA spécifiques, rollback, sauvegarde externe et restauration, contrôles opérateur propres au pont. La baseline métier et WF00 ne changent pas ici ; aucun workflow métier actif ni modification de l'automatisation ChatGPT.
