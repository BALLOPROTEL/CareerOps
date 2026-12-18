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
  lecture SQL est réalisée par le harnais existant sous le rôle runtime, avec
  tenant fictif fixe. Aucun socket Docker, mot de passe DB, profil ou connecteur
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
  sécurisé, gestion et rotation des secrets, véritable adaptateur DB avec cycle
  de vie des connexions, tests d'indisponibilité et de concurrence, recette
  opérateur. Les décisions et réservations doivent toujours être revalidées
  atomiquement en PostgreSQL ; le flux n8n ne peut pas autoriser lui-même un envoi.
