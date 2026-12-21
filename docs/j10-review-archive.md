# J10 — candidat d'archive de revue privée (simulation)

Ce lot ajoute uniquement une primitive **hors des services HTTP/n8n**, pour un
appelant de confiance possédant déjà un dépôt de lecture lié à un tenant et une
liste d'offres acquises conformément à la politique de sources. Aucun nouvel
accès PostgreSQL, aucune réservation, aucune publication de workflow, aucun
envoi. Les images de services ne sont pas modifiées.

- archive v1 canonique : tenant, identité minimale de l'offre, versions
  approuvées, preuves, PDF et message, empreintes SHA-256 ; seules les offres
  planifiées en simulation sont exportées, sans description brute ni URL ;
- un à dix brouillons, PDF limité à 2 Mio chacun, message à 32 Kio,
  enveloppe à 30 Mio ; validation de la revue existante avant chiffrement ;
- destinataire X25519 age explicite, appel sans shell, borné à 30 secondes,
  erreurs génériques, aucun mot de passe ni clé privée dans le code ;
- aucun fichier en clair ni sortie de contenu sur stdout par cette primitive ;
  seuls les octets chiffrés sont retournés au futur appelant privé ;
- relecture du tenant, de l'état de simulation, quota, arrêt et profils
  approuvés avant et après le chiffrement ; rejet si changement observé.
  Ces lectures ne constituent pas une autorisation transactionnelle d'écriture.

## Qualification

Tests unitaires (dont refus, limites, intégrité, déduplication et changement
de l'arrêt d'urgence). J02 exécute en plus une vraie génération PDF sur le
profil fictif, deux identités age éphémères, une écriture de recette en 0600
dans un répertoire temporaire, lecture/déchiffrement et vérification des
empreintes, refus d'une mauvaise clé et d'un chiffré modifié/tronqué. Le
répertoire et les clés de recette sont supprimés en fin de test. Aucune
donnée du VPS n'est appelée.

## Publication privée candidate (#57)

Un module opérateur distinct reçoit un descripteur déjà ouvert vers un
répertoire approuvé et une configuration de confiance tenant/destinataire.
Il refuse un tenant différent et un répertoire non détenu par l'UID effectif
ou dont les droits diffèrent de 0700. Cette association est un contrôle
de cohérence ; la provenance de la configuration et l'authentification
de l'opérateur ne sont pas démontrées par ce module.

L'archive est générée et chiffrée comme en #56, puis écrite uniquement sous
forme chiffrée dans un fichier temporaire opaque créé en exclusivité
(0600, sans suivre un lien symbolique). Le contenu est synchronisé sur disque.
Le contexte est revérifié avant la publication par lien atomique sans
écrasement. Le fichier temporaire est ensuite retiré et le répertoire
synchronisé. En cas d'échec après publication, le nom opaque est remonté
pour réconciliation ; aucun retry automatique. Une interruption brutale
peut laisser un fichier pending chiffré, à traiter par l'opérateur.

J02 réutilise la recette réelle age/PDF sur le fichier créé par cette
primitive, avec un dossier distinct des clés de test et vérification
des permissions, de l'intégrité, de l'absence de fichier pending et des
refus cryptographiques. Les tests locaux couvrent également les collisions,
symlinks, défauts de permissions, changement de stop et échecs de publication.

## Réserves

La primitive de publication est candidate, pas un service de stockage
durable opérationnel ni un export opérateur autorisé. Restent à qualifier
la provenance de l'association tenant/destinataire et du répertoire,
la limite de stockage totale, la conservation, la réconciliation après
interruption, la restauration opérateur, les droits et la rotation de clés,
sans ajouter de droit d'écriture au lecteur n8n. L'atomicité du fichier
n'est pas une transaction avec la base : aucune garantie atomique face à
un changement d'état concurrent. Aucune garantie de durabilité du VPS
avant recette sur son système de fichiers. Ne pas brancher le module à un
workflow ou à un endpoint avant ces qualifications. Le VPS reste inchangé.
