# J10 — candidat conteneurisé du pont de lecture

**Qualification uniquement.** Aucun déploiement, publication d'image, modification
de Compose métier, LOGIN live, migration, changement HBA/TLS live ou activation de
workflow. Le statut reste pilote technique sur VPS en simulation, stop actif,
zéro envoi CareerOps ; automatisation ChatGPT préservée.

## Preuves opérateur du 19 décembre 2026

- #40 : restauration isolée V3 et NOLOGIN, égalité six indicateurs, droits et
  refus SQL, TLS verify-full PostgreSQL / SCRAM PASS. Le pont hébergé sur la
  passerelle de l'hôte répond depuis l'hôte, mais le conteneur n8n sans route
  par défaut obtient ETIMEDOUT avant tout événement HTTP. Le mécanisme précis
  de filtrage n'est pas établi ; aucune modification du pare-feu.
- Recette synthétique pair-à-pair : image n8n exacte sur réseau interne, HTTPS
  vérifié 200, mauvais SAN et CA inconnue refusés, import/exécution CLI et
  CAREEROPS_GATE_BLOCKED (rc=1) avec statut fictif. Nettoyage et empreintes
  live/externes PASS ; dashboard #39 actif, WF00, V3, stop, zéro envoi.

## Architecture candidate

Deux réseaux Docker **internes** distincts : app-gate et database. Le pont
est relié seulement à ces deux réseaux et écoute uniquement sur son adresse
IPv4 app-gate, port 8443 non publié. Aucune écoute sur l'interface database.
Le client n8n atteint le pont par le nom TLS dédié
`careerops-n8n-bridge.internal`. Une éventuelle connexion future du n8n
métier au réseau app-gate requiert une recette séparée ; le réseau app métier
actuel n'est pas interne et ne doit pas servir de réseau du pont.

Le point d'entrée impose UID/GID 10001, racine et montage de credentials en
lecture seule, no-new-privileges, capacités nulles, absence de route par
défaut IPv4 et IPv6 non-loopback, adresses privées distinctes, fichiers fixes
sans symlink (0500 répertoire, 0400 fichiers). Aucune credential en
environnement ou ligne de commande. Les credentials SQL et HTTP distincts
sont fournis par l'opérateur, jamais générés par ce service. Le contrat
HTTPS et la connexion PostgreSQL sont ceux de #40 ; aucun accès additionnel.
L'adresse source côté DB devra être vérifiée par PostgreSQL et seule cette
adresse /32 autorisée par le HBA du clone. Le service reste strictement
lecture seule ; l'observation du statut n'autorise jamais une réservation.

## Image et CI

La première CI a résolu le tag Alpine 3.25.1 en digest officiel ; le
Dockerfile et le build fixent désormais ce digest exact et un contexte minimal
explicitement listé. Le premier scan 35 paquets (Python 3.14, psycopg2 2.9.13)
a passé le seuil HIGH/CRITICAL ; le smoke a refusé la CA de fixture faute
de keyUsage. La CA et le certificat de fixture sont corrigés pour validation
X.509 stricte, sans assouplissement TLS ni autorisation de déploiement. Les versions APK effectivement
installées, la provenance, l'empreinte du code, l'ID de l'image et le tar
sont conservés ; la résolution des packages n'est pas déterministe entre
deux builds. Le tar qualifié est l'unique artefact prévu pour une recette
ultérieure, pas une nouvelle reconstruction sur le VPS. Scan de l'image
exacte Trivy HIGH/CRITICAL sans exception et vérification de la couverture
Alpine, Python et psycopg2. Le smoke vérifie le processus réel sur deux
réseaux internes, TLS, 401/405/503 en l'absence de DB et absence d'écoute
sur l'interface database. Le smoke n'est pas la recette SQL complète.
L'artefact privé n'est conservé que sur succès de ce job ; aucun push
registry, aucune clé privée ni fixture dans l'artefact.

Avant toute activation : CI verte et revue sécurité, restauration isolée
de la sauvegarde externe V3, image exacte qualifiée, nouveau pair TLS,
règles HBA /32 clone, contrôle de la source, vraie lecture des six
indicateurs, refus ACL/TLS/auth, gate n8n bloqué, 503 si DB inaccessible,
rollback et comparaison live/externe. Puis seulement plan de déploiement
séparé, sauvegarde/restauration et autorisation. J09/J10 restent ouverts.
