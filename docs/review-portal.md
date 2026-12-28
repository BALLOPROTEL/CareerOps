# CareerOps — espace de revue permanent

Priorité produit du 26/12/2026, #22 et #24 : usage quotidien depuis un
navigateur, sans scripts WSL, tout en conservant zéro envoi. Autorisation
opérateur : une zone privée permanente séparée de la production, isolée
sans sortie réseau ni capacité d’envoi ; CV chiffrés. Pas de nouveau
domaine ni abonnement ; accès privé stable envisagé via WireGuard sur le
VPS déjà payé (installation et validation initiales séparées).

## Parcours utilisable

- Vue d’ensemble : nombre de brouillons, CV validés, CV du jour, envois zéro.
- Offres : demande de collecte depuis la page, statut des résultats, approbation
  des instantanés exacts, qualification, cases à cocher, descriptions et liens
  originaux, génération de 1 à 10 CV. Pas de formulaire terminal.
- Documents : PDF téléchargeable, message à relire, validation du CV
  uniquement. Historique conservé après fermeture/réouverture et redémarrage.
- Statistiques : compteurs calculés sur la base de revue, sans assimilation
  aux envois réels. Pas de taux de réponse inventé.

Le moteur #59 est conservé. La sélection web ajoute une exclusion
conservatrice des fonctions hors cible/senior/manager et des exigences
d'expérience explicites ; lecture humaine des annonces toujours nécessaire.
La limite du coffre, 10 nouveaux brouillons par jour Europe/Paris, est
distincte du quota de réservations. Le coffre refuse les identités ou
clés canoniques déjà sauvegardées et les variantes textuelles identiques
dans une sélection. Le coffre ne peut envoyer aucun dossier.

## Déploiement distinct, pas un accès public

Cette PR fournit l’application, le runtime, le collecteur séparé et sa
configuration systemd. **Elle ne crée pas ni ne déploie un serveur sur le
VPS à elle seule.** Le déploiement opérateur unique reste à qualifier
avec l'image exacte et les sauvegardes. Ne jamais remplacer le service
live 8765, ni raccorder le runtime à la base live.

1. Provisionner une copie de la base métier V3 depuis la sauvegarde
   qualifiée, dans un conteneur PostgreSQL **distinct** avec stockage
   dédié. Réseau Docker none, seule interface loopback, adresse
   10.77.0.17/32 ; aucune route externe, aucun port publié, aucun n8n
   ni expéditeur. Vérifier la révision, le mode simulation, zéro envoi
   et le profil documentaire V3. Restaurer le lecteur TLS/READ ONLY
   exact avec le wrapper tenant fixe et HBA limité à la source clone.
   La génération est possible uniquement lorsque le contrôle de simulation
   de cette zone est autorisé ; le runtime ne possède aucun droit de
   modification des contrôles. L'arrêt d'urgence réel n'est jamais levé.
2. Créer un UID collecteur dédié différent de 10002, groupe 10002.
   Sous /var/lib/careerops-review : feeds propriétaire collecteur/groupe
   10002 mode 2750 ; requests propriétaire 10002/groupe 10002 mode 2750 ;
   vault propriétaire 10002 mode 0700 ; runtime propriétaire root
   (fichiers credential propriétaire 10002 mode 0400, répertoire traversable
   uniquement par UID dédié). Ni secrets ni coffre lisibles du collecteur.
   Préparer la paire age X25519, protéger la clé d'identité 0400, effectuer
   une sauvegarde chiffrée et un test de restauration du coffre + clé.
3. Copier les modules source exacts dans /opt/careerops-review
   root-owned (collecteur uniquement). Résoudre l'IPv4 publique de
   api.lever.co, vérifier DNS/TLS. Générer l'unité
   careerops-public-collector.service avec le script du dépôt et installer
   le timer. Avant activation, démontrer que 127.0.0.1:8765 répond sur
   l'hôte mais est refusé dans l'unité réelle, et que seul l'IPv4 autorisée
   est accessible. Ne pas assouplir la règle si l'IP ou TLS échoue.
   L'unité ne connaît ni profil ni credential, seulement le marqueur de
   requête public et les quatre flux approuvés. Le résultat conserve les
   précédents instantanés complets en cas d'échec individuel ; fraîcheur
   24 h et vérification des sources 30 jours restent contraignantes.
4. Démarrer l'image review CI exacte avec l'entrypoint
   /usr/bin/python3 -I -B -c "import sys; sys.path.insert(0,'/opt/careerops'); from careerops.portal_runtime import main; main()"
   dans le même namespace que le clone (network container:<clone>),
   root FS read-only, cap-drop ALL, no-new-privileges, UID/GID 10002.
   Monter runtime read-only vers /run/careerops-portal, feeds read-only
   vers /feeds, requests read-write vers /requests, vault read-write vers
   /vault. Répertoire runtime contient config.json (clés exactes tenant,
   collector_uid, recipient, origin), postgres-password, operator-password,
   postgres-ca.pem, age-identity.key, tous 0400 et source mount RO.
   Le coffre utilise SQLite privé pour les métadonnées et age pour les
   contenus PDF/message ; pas de données candidat en clair dans les
   fichiers d'archive. Le runtime refuse le démarrage hors du namespace
   exclusivement loopback et réutilise TLS verify-full READ ONLY.
5. Exporter le seul HTTP 127.0.0.1:8766 par le relais local contrôlé,
   jamais de port DB ni n8n. Pour l'accès quotidien sans domaine : endpoint
   VPN privé sur le VPS, connexion depuis les appareils autorisés et
   reverse proxy HTTPS uniquement sur l'IP VPN ; certificat privé avec
   SAN IP et CA de confiance installée sur les appareils. Conserver
   l'authentification opérateur. L'origine exacte HTTPS (ou loopback SSH
   pour la recette) est fixée dans config.json et les POST exigent cette
   origine et jeton CSRF. Pas d'URL publique, pas de désactivation TLS.
6. Superviser le clone, la réattribution IP loopback, le portail et le
   collecteur au redémarrage. Vérifier HTTPS privé, deux navigateurs,
   génération complète depuis UI, validation, PDF/messages et statistiques
   retrouvés après redémarrage, egress réellement bloqué, stop live actif,
   WF01 non publié, zéro envoi. Ne pas déclarer la mise en service avant
   cette recette.

La relève des annonces se déclenche depuis l'interface : un seul marqueur
fixe, sans URL décidée par le navigateur ni donnée de profil. Le collecteur
tourne seulement pour un nouveau marqueur, jusqu'à la page vide, avec
délai borné. Aucun flux incomplet n'est nouvellement admis.
