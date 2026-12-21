# J10 — n8n natif et image de revue exacte : recette CI proposée

Baseline : #51 fusionnée, main `eb8fa8950d084da2c86db361a9b390dd82b848d0`.
La recette de #51 conserve les dix sondes HTTPS Python, l'image archivée
exacte scannée, PostgreSQL synthétique TLS et les empreintes des données.
Cette tranche ajoute un **client n8n réel** de cette même image de revue,
avec credential HTTP Header Auth chiffrée par n8n et workflow manuel non
publié. Elle ne modifie aucun module de production, workflow VPS ou rôle SQL.

## Critères proposés

- Utiliser exclusivement le digest n8n épinglé par Compose, avec identité
  d'image vérifiée, préchargé avant exécution isolée. Aucun port publié,
  un seul réseau app interne, pas de route par défaut IPv4/IPv6, utilisateur
  1000, rootfs RO, caps nulles, no-new-privileges, données SQLite en tmpfs.
- Démarrer chaque n8n neuf sur loopback sans workflow ni credential ; attendre
  readiness et arrêter avant réception du secret synthétique par stdin.
  Importer via CLI native, vérifier l'export chiffré sans secret clair et
  le workflow inactif, supprimer les fichiers d'import/export avant exécution.
  Aucun jeton inline, pas de noeud Code, webhook ou déclencheur planifié.
- POST HTTPS sans corps vers l'image de revue #51 ; test du statut et
  de l'intégralité du JSON dans le workflow, sans tolérance sur les compteurs.
  Six cas indépendants : stop 409, jeton incorrect 401, nom TLS incorrect,
  CA absente, résultat REVIEW_ONLY exact 200, quota épuisé 409.
  Les deux cas TLS doivent échouer avec un diagnostic certificat spécifique,
  pas une erreur d'import, une absence de réseau ou un timeout.
- Après chaque cas, mêmes empreintes des lignes métier et disparition du
  conteneur et de son endpoint. Les seuls changements du quota/stop sont
  ceux de préparation du clone déjà vérifiés en #51. Stop restauré, zéro
  envoi. Aucun résultat brut n8n, SQL ou secret dans le journal ; seuls
  marqueurs de qualification et catégories bornées.

## Limites

Recette directe du client n8n vers le runtime de revue réel, distincte du
parcours complet des deux services conteneurisés (pont de statut puis revue).
La CI J02 existante qualifie déjà le workflow à deux endpoints via harnais
Python ; cette nouvelle preuve ne certifie pas l'orchestration conjointe
avec deux images exactes ni deux credentials sur le VPS. Persistance du
workflow métier, restauration transport, provenance réelle des offres,
charge, stockage des livrables et déploiement opérateur restent à qualifier.
L'automatisation ChatGPT existante reste inchangée. Aucun connecteur externe
ou envoi n'est autorisé, même en cas de CI verte. Cette page énonce les
critères de recette et ne constitue pas un résultat de test.

## Première CI et remédiation ciblée

La première CI #52 est à 5/6 : l'image de revue scannée et le smoke sont PASS, mais le téléchargement du digest n8n échoue avant le démarrage de la recette intégrée (run 50767826024). J02 sur le même head a acquis ce même digest et est PASS. La cause exacte du premier refus n'était pas exposée par le harnais. Trois tentatives bornées (15 s, 45 s d'attente) du même digest, sans substitution, et catégories d'erreur sans sortie brute ont été ajoutées ; refus immédiat des erreurs d'authentification, manifeste ou intégrité. Huit tests purs locaux PASS. Nouvelle CI requise, aucune qualification intégrée alléguée.

Sonar a détecté deux alertes (Blocker et Medium) sur le hash bcrypt public de bootstrap, bien que fictif et limité à un listener loopback sans workflow ni credential. Remédiation sans suppression d'alerte : hash unique généré par bcrypt de la distribution du runner, à partir de 32 octets aléatoires jamais transmis au processus n8n ni journalisés. Dépendance `python3-bcrypt` installée uniquement dans le job de qualification, aucun changement image ou VPS. Neuf tests purs PASS ; deux générations locales distinctes et format bcrypt validés sans affichage des valeurs. Nouvelle analyse Sonar requise.


## Qualification du head précédent et durcissement des preuves

Head `6977df1dc12e9175a278b5cad8e573bfae89fdac` : six workflows PR PASS, Quality Gate Sonar PASS, 0 nouveau problème, 0 accepté, 0 hotspot, deux fils Sonar résolus automatiquement ; couverture Sonar non instrumentée (0,0 %). Run Review image 50769457741 / job 156668249482 : image exacte `sha256:3b955288846770bffd33742e6e96da23682993d75fc3e744800adce09e0fd018` scannée et smoke PASS, dix sondes HTTPS, six cas n8n natifs PASS, empreintes métier inchangées, stop restauré, zéro soumission. Cette preuve concerne ce head précis.

La relecture suivante a identifié deux cas limites de la preuve : un export avec état actif contradictoire ne doit jamais être accepté ; dans un message de registre mixte, les refus d'intégrité, d'authentification ou de manifeste doivent primer sur les motifs transitoires. Durcissement CI uniquement, tests locaux ciblés 10/10 PASS (dont cas Node.js), syntaxe JavaScript et compilation Python PASS. Nouvelle CI intégrée, Sonar et revue du nouveau head obligatoires ; pas d'activation VPS ni de changement métier. Le parcours conjoint des deux images/credentials reste à qualifier séparément.
