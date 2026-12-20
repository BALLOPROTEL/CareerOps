# J03 / J10 — décision opérateur privée et liée aux octets

Ce lot ne collecte ni n'envoie de candidature. Il ne contient pas de manifeste
d'approbation réel et ne modifie pas le catalogue public : ses sources restent
désactivées. Le futur service devra exiger trois entrées privées distinctes :

- Catalogue de source JSON v1, au plus 128 Kio ; contrat existant (identité,
  employeur, hôtes, preuve de lien vers le board, date et enabled).
- Instantané de source JSON v1 exact (2 Mio, 500 offres au maximum, 24 h).
- Credential de décision opérateur séparée, au plus 4096 octets, JSON v1
  contenant exactement : version entière 1, source (identifiant Board),
  catalog_sha256, snapshot_sha256, approved_at (UTC en secondes avec Z),
  approved et egress_qualified (booléens, tous deux true).

Les deux empreintes SHA-256 sont conservées dans la credential opérateur,
pas dans la source ou la requête HTTP. La bibliothèque vérifie l'enveloppe,
les doublons et constantes JSON, compare les empreintes exactes, sélectionne
un seul Board et passe par la politique existante (enabled, identité exacte,
vérification datant de 0 à 30 jours et egress qualifié). Refus si la décision
est antérieure à l'observation du lot ou à la date de vérification du board,
ou postérieure à l'horloge UTC. Aucune valeur par défaut permissive.

L'admission vérifie l'intégrité, **pas** une signature de l'opérateur, la
légalité de la collecte, la véracité de la date, ni une preuve active de
l'isolation réseau. La provenance et protection de la credential restent à
qualifier : la décision est une assertion d'un opérateur autorisé. Une
source ou un client HTTP ne doit jamais pouvoir écrire ces entrées.
Le hash seul ne confère aucune autorisation.

## Vérification au runtime

La fabrique candidate build_https_operator_review applique l'admission avant
l'ouverture du listener TLS. Elle utilise ensuite le handler privé de #47
et recontrôle avant SQL et après rendu la fraîcheur du lot et la fenêtre
de politique. À UTC minuit au début du 31e jour après vérification, la
politique expire même si l'instantané a moins de 24 h. Une horloge reculant
avant la décision bloque aussi le résultat. 409 sans données privées ni
effet métier. Les autres gardes (authentification, stop, quota, lecture seule,
TLS dédié, refus CA/nom/credential) restent identiques. Les fabriques
historiques de test sont conservées ; elles ne sont pas un entrypoint live.

Les tests candidats utilisent des données fictives, dont une admission
n8n/HTTPS/SQL avec heure de test 23:59:30 et un déplacement de cette seule
horloge de 60 s pour prouver le refus du jour 31, puis celui du lot périmé.
Pas de modification de l'horloge hôte. Aucun catalogue réel, credential
réel, déploiement, file d'écriture ou nouveau LOGIN.

La décision n'est pas révoquée dynamiquement : changement de politique,
révocation ou renouvellement impliquent un arrêt contrôlé puis un
redémarrage avec nouvelles preuves. Le mécanisme de credential privé
en lecture seule, l'entrypoint non-root, la topologie réseau, les limites
de génération, les preuves durables et l'exploitation restent à qualifier.
Le statut CV V3, la simulation, l'arrêt actif, WF00/WF01 et l'automatisation
ChatGPT existante restent inchangés.
