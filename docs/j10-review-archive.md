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

## Réserves

Ce lot ne constitue ni une solution de stockage durable ni un export
opérateur autorisé. Une tranche distincte devra définir et qualifier
l'association tenant/destinataire, la publication atomique sans écrasement,
la conservation, la restauration opérateur, les droits et la rotation de
clés, sans ajouter de droit d'écriture au lecteur n8n. La recette ne
démontre pas de garantie atomique face à un changement d'état concurrent.
Ne pas brancher le module à un workflow ou à un endpoint avant cette
qualification et la recette opérateur. Le VPS reste inchangé.
