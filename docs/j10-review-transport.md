# J10 — appel privé n8n vers la préparation de revue

## Contrat de bibliothèque (aucun service VPS)

`make_review_handler(repository_scope, offers, token)` traite exclusivement
un POST sans corps sur `/v1/review-batch`. Le lot analysé et le tenant sont
fournis côté service de confiance ; jamais par la requête. Le credential Bearer
est dédié, distinct du lecteur de statut ; la comparaison est en temps constant.
Absence de query, corps, transfert fragmenté et Expect. Les méthodes autres que
POST, mauvais credential ou route inconnue sont refusés avant toute lecture.
La cible est vérifiée sur la ligne de requête brute HTTP/1.0 ou HTTP/1.1 ;
les doubles slashs normalisés, les en-têtes mal formés, repliés ou contenant
des caractères hors ASCII imprimable (sauf tabulation) sont rejetés avant
l'authentification et l'ouverture du dépôt. Tests de régression sur socket brut.
Un seul calcul simultané par fabrique, refus 429 en cas de contention. Les
erreurs n'exposent ni détail SQL, ni contenu privé, ni credential.

Le moteur #42 relit lui-même l'état et les profils approuvés, refuse en
particulier stop/quota/mode invalide, et vérifie les empreintes des pièces.
Le transport ne renvoie que le résultat REVIEW_ONLY et sept compteurs bornés,
types stricts, somme cohérente, zéro réservation créée et zéro envoi. PDF et
message restent en mémoire du moteur privé ; aucun fichier, sauvegarde ou
écriture métier. Le résultat ne signifie ni réservation ni autorisation de
soumission. Le contrôle reste observationnel, sans verrou de quota.

## Recette proposée en CI uniquement

Le harnais J02 utilise le vrai n8n et le vrai PostgreSQL **jetables**, le
lecteur de statut TLS existant (inchangé), puis un deuxième listener HTTPS
éphémère sur le réseau interne CI, port distinct, token distinct, même
certificat hôte synthétique. La CA et le certificat de test déclarent leurs
usages et identifiants de clé, vérifiés via OpenSSL en mode X.509 strict
avec nom d'hôte et usage serveur ; aucune vérification TLS désactivée. Le workflow manuel non publié utilise le gate
existant et enchaîne le POST de revue si autorisé. Un second IF vérifie les
huit champs exacts de la réponse ; aucune donnée documentaire dans le
workflow. Test token du lecteur refusé par le deuxième listener, et refus
indépendants stop/quota par requête HTTPS vérifiée directement dans CI.
Les refus TLS/CA/nom, statuts et tests de persistance/restauration existants
restent exécutés. Le harnais lit les trois fonctions métier de la base
fictive avec SET LOCAL ROLE runtime dans des transactions READ ONLY, une
par lecture, jamais de SQL venant de la requête.

La bibliothèque n'implémente pas de listener TLS de production. Le listener
de test n'est pas réutilisable en live. Restent à qualifier avant tout
déploiement : identité SQL de composition dédiée liée au tenant, source
d'offres autorisée et confiance/egress, transport privé borné (workers,
délais et budget), credential native n8n, stockage privé des brouillons
et cycle de vie, sauvegarde/restauration et rollback. Aucun élargissement
des ACL des deux lecteurs existants, pas de modification WF00/WF01,
du profil V3, du dashboard, de la simulation, de l'arrêt d'urgence ou
de l'automatisation ChatGPT.
