# J10 — frontière HTTP de lecture et recette n8n/SQL

**Qualification CI uniquement**, pas un service déployé. Ce lot relie le gate n8n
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

