# J10 — entrypoint privé de composition (candidat, non déployé)

Le module careerops.review_runtime est un point d'entrée de qualification.
Il ne peut pas collecter, réserver, soumettre, publier de workflow ou
provisionner une identité SQL. Aucune image, unité hôte ou configuration
Compose live dans cette tranche. Les bibliothèques de test restent distinctes.

## Contrat runtime à qualifier en conteneur

- UID/GID dédiés 10002:10002 (proposition de qualification, à confirmer
  sans collision dans l'image et le périmètre hôte), pas de groupe additionnel,
  rootfs RO, NoNewPrivs, toutes capacités à zéro, aucun port publié.
- Refus des variables PG* et SSLKEYLOGFILE ; aucun argument de configuration
  ni credential d'environnement. Aucun chemin fourni par HTTP.
- Répertoires fixes : /run/careerops-review (root:root, 0555, RO) avec
  exactement runtime, input, approval (10002:10002, 0500, RO).
  Les trois sous-répertoires doivent être des montages indépendants RO,
  sous contrôle opérateur ; en particulier l'acquéreur du lot ne doit jamais
  pouvoir modifier approval ni les credentials runtime.
- Fichiers réguliers 0400, 10002:10002, RO, bornés, sans lien ni inode réutilisé,
  liste exacte. runtime contient network.json, postgres-password, http-token,
  postgres-ca.pem, https-cert.pem, https-key.pem ; input contient catalog.json
  et snapshot.json ; approval contient uniquement approval.json. Aucun secret
  dans les exemples ou Git. Lectures par descripteur de répertoire.
- network.json exact : app, database, database_source (IPv4 RFC1918 canoniques
  et distinctes), tenant_id (UUID canonique). L'opérateur doit qualifier
  l'identifiant tenant contre le binding SQL, TLS verify-full, certificats
  distincts, HBA source /32, deux réseaux internes dédiés, routes et isolation
  pair-à-pair. Le service vérifie l'absence de route par défaut IPv4/IPv6 selon
  la garde existante, la présence locale des deux adresses et la sélection
  de source DB par une socket UDP sans envoi.
- Chaque transaction du runtime exige, en plus de l'identité SQL et READ ONLY,
  ssl=true et la source exacte observée côté PostgreSQL (pg_stat_ssl).
  Aucun nouvel EXECUTE ni accès métier ; un test J02 CI utilise cette garde
  sur toutes les lectures réelles et exige le refus d'une source inattendue.

La vérification de modes, montages et inodes n'est pas une preuve de
provenance ou d'isolation host/root : un administrateur hôte peut modifier les
sources. Les fichiers doivent rester stables pendant la vie du service ;
rotation/révocation par arrêt contrôlé et requalification. L'absence de route
par défaut ne prouve pas l'absence de tout egress ni des autres pairs :
la topologie et les ACL doivent être qualifiées séparément.

## Démarrage

1. Garde processus, montages et fichiers ; vérifier deux secrets distincts,
   config et admission opérateur complète (#48) avant accès SQL.
2. Contrôle route locale, ouverture d'une transaction SQL dédiée TLS source
   exacte, read_dashboard exigeant simulation et zéro envoi ; rollback/close.
   Un arrêt d'urgence actif n'empêche pas la disponibilité du service :
   aucune génération tant que le gate reste bloqué.
3. Recontrôle fraîcheur puis listener HTTPS sur seule IP app et port fixe
   8444 (proposition de qualification). Quatre workers, une génération
   simultanée, POST authentifié sans body, statut agrégé uniquement,
   aucune route d'écriture. Erreurs de démarrage constantes, sans secrets.
   Aucun stockage de CV ni message, aucune réservation ou soumission.

## Restant

Tests unitaires sur modes, fichiers et permissions (RO et propriétaire root
simulés en local, à contrôler réellement dans conteneur), garde identité,
route, ordre de démarrage/refus et source SQL. CI J02 doit qualifier la
source SQL réelle. La construction de l'image dédiée (ReportLab, polices
DejaVu aux chemins attendus, psycopg2, base verrouillée et scan), la recette
en conteneur non-root avec montages réels et réseau interne, les ressources
et limites de génération, les preuves durables et la restauration transport
restent **non qualifiées**. Ne pas lancer ce candidat sur le VPS. V3, stop,
simulation, WF00/WF01 et automation ChatGPT existante inchangés.
