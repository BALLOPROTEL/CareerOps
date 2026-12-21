# J10 — prochaine recette intégrée du runtime Docker (qualification CI proposée)

La PR #50 est fusionnée : les six workflows post-fusion du main
`ed060a9f41441f2ed778d28971c4c4dc9886881c` ont réussi.
Cette recette CI doit s'adosser à cette baseline, sans reconstruire
l'image entre le scan et son exécution. Le manifeste qualification.sha256,
la source Git et l'identité de l'image doivent être vérifiés ; charger
l'archive exacte et vérifier de nouveau son identité avant le démarrage.

## Topologie de qualification

- Projet PostgreSQL synthétique neuf, nommé careerops-j02-ci sur le runner
  dédié afin de réutiliser les scripts de provision et migrations existants.
  Refuser projet/volumes/réseaux/.env préexistants, ne jamais accepter de
  paramètre hôte ou credentials externes.
- Deux réseaux Docker internes supplémentaires, distincts et sans port
  publié. PostgreSQL est sur réseau DB uniquement (en plus de sa baseline
  de test), runtime sur les deux, client de recette jetable sur le réseau app seulement.
  Les plages sont proposées par Docker IPAM puis recréées explicitement et
  vérifiées pour les IP de fixture ; aucune IP hôte codée en dur.
  CA PostgreSQL et CA HTTPS distinctes. TLS PostgreSQL avant HBA hostssl,
  certificats dans un répertoire privé PGDATA (0700, fichiers 0600),
  lecteur NOLOGIN avant activation synthétique, source exacte /32 et
  refus autres rôles/replication sur le nouveau réseau.
- Trois montages de runtime 10002:10002 strictement RO, contenu fictif
  frais, approbation indépendante, aucun accès internet, rootfs RO,
  NNP/caps nulles, ressources bornées. Aucun secret live.
- Le pair de recette utilise seulement une CA publique et un jeton HTTPS
  synthétique ; aucune credential SQL, aucun réseau DB, aucune publication.
  Le raccordement n8n réel et sa credential chiffrée dédiée restent une
  tranche suivante distincte.

## Critères d'acceptation

1. Démarrage du vrai entrypoint de l'archive, PostgreSQL TLS verify-full
   et source exacte ; refus transport clair, autres DB, CA/nom/secret,
   accès aux tables et fonctions non autorisées. Aucun élargissement ACL.
2. Appairage HTTPS valide, refus CA/nom/mauvais token, méthodes et corps
   interdits ; aucun listener sur interface DB. Arrêt actif = 409.
3. Dans le clone uniquement, arrêt levé sous contrôle : réponse agrégée
   exacte REVIEW_ONLY, PDF/message produits en mémoire, zéro écriture ni
   envoi. Le client HTTPS jetable vérifie les champs exacts. Contrôle quota
   par réservation fictive du harnais, puis retour à stop actif.
4. Empreintes des lignes métier inchangées autour de chaque requête ;
   différencier les mutations intentionnelles du harnais pour préparer
   profil, état et quota. Aucune opération de soumission.
5. Nettoyage complet y compris LOGIN/volumes/CA/clés/fixture et réseaux ;
   fusion uniquement après CI et revue exacte. Réserve : recette
   opérateur restaurée, n8n métier, transport durable, limites de charge,
   stockage et provenance réelle restent à qualifier.

Cette page ne certifie pas l'exécution ni n'autorise le déploiement. La CI doit exécuter le harnais après le smoke et l'archivage des preuves de la même image ; ces preuves ne constituent pas une qualification intégrée si cette étape échoue.

En cas d'échec d'une sonde, seuls le nom de l'étape et la classe d'erreur
fictive sont journalisés : jamais le contenu SQL, les secrets, les réponses
privées ou les exceptions brutes. Les sondes vérifient les protections du
processus et les refus explicites sans assouplir les conditions du runtime.

Les tests négatifs de réplication exigent le refus HBA spécifique à la
réplication physique (distinct du refus HBA de connexion ordinaire). Les
clients ne peuvent choisir que des alias DNS et des requêtes de fixture
fixes ; l'IP de chaque alias est affectée par le harnais sur son réseau
interne. Une destination arbitraire est refusée avant connexion.

La requête annonçant un corps non nul exige HTTP 400 exact, sans que le
serveur lise le corps. Une seconde sonde envoie effectivement un octet avec
TLS préalablement vérifié ; seule la même réponse 400 ou une fermeture
immédiate après envoi complet est admise pour ce cas particulier. Si les
en-têtes arrivent avant la fermeture, le statut 400, le type JSON,
Cache-Control et la longueur exacte sont exigés ; les octets de réponse
partiels doivent correspondre au préfixe du JSON de refus. Toutes
les autres sondes exigent leur réponse exacte (ou leur erreur de certificat
attendue), avec marqueurs indépendants par cas.
