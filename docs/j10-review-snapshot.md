# J03 / J10 — admission privée d'un instantané de source

## Contrat candidat, hors ligne

Aucun flux réel n'est activé, même si le catalogue existe. Le futur opérateur
doit fournir la décision de politique de sources déjà qualifiée
(`authorized_boards`, configuration exacte, `enabled`, approbation explicite,
vérification récente et egress qualifié). Un instantané ne peut ni modifier
cette politique ni s'auto-approuver.

`load_review_snapshot(raw, expected_sha256=..., approved_boards=..., now=...)`
reçoit les octets UTF-8 d'un lot préalablement acquis et approuvé, avec une
empreinte SHA-256 attendue obtenue **séparément** d'une configuration opérateur
de confiance, pas du fichier ou d'une requête n8n. L'empreinte contrôle
l'intégrité, pas l'identité de l'acquéreur, le droit d'accès, ni la véracité
de la date déclarée. Le runtime et son mécanisme de preuve d'approbation
restent à qualifier.

Enveloppe JSON exacte : version entière 1, source égale à l'identifiant du
Board approuvé, `observed_at` UTC en secondes (suffixe Z), `payload` JSON du
fournisseur. Clés dupliquées et constantes non JSON rejetées. Plafond 2 Mio
et 500 offres ; pas de troncature ou d'acceptation partielle. L'adaptateur
existant analyse les offres en utilisant exclusivement le Board approuvé
(hôtes de liens, employeur et identité source). Aucune requête HTTP, aucun
fichier écrit ni lecture SQL à l'admission. Une erreur n'est pas assimilée à
un lot vide ; un flux valide explicitement vide reste possible.

## Fraîcheur et intégration

Choix initial prudent : 24 heures maximum depuis l'observation UTC, date
future refusée. Horloge fiable et consciente du fuseau exigée. Le nouvel
écouteur candidat construit le handler sur un instantané admis et recontrôle
la fraîcheur **avant** l'ouverture SQL après authentification, puis après
le rendu et la fermeture SQL avant de renvoyer le résumé. Un lot expiré
refuse le résultat entier (409), même s'il était frais au démarrage ou au
début du rendu ; pas d'artefact conservé ni soumission. Le contrôle
observatoire ne remplace ni contrôle transactionnel du quota, ni
revalidation de l'ouverture d'une offre avant action, ni vérification
continue de la politique opérateur. Le runtime devra requalifier la
politique en cas de modification et renouveler le lot avec une preuve
d'approbation ; aucun rafraîchissement automatique ici.

Le listener #46 reste compatible avec les fixtures de confiance existantes.
La recette CI candidate n8n/HTTPS/SQL utilise le nouvel instantané fictif
de quatre annonces (dont un doublon de référence) et doit vérifier exactement
un rendu, une revue, un doublon, un différé, zéro réservation créée et zéro
envoi. Le harnais avance son horloge fictive pour tester, indépendamment
du gate, l'expiration puis revient à l'instant fictif initial. La preuve
de déduplication intersources existante est conservée séparément.
La vérification réelle Docker/PostgreSQL reste une condition de fusion.

## Réserves

Pas d'entrypoint ni image runtime de revue, pas de credentials de production,
pas de source réelle, pas de stockage documentaire, pas d'autorisation de
déploiement. La limite 24 h est un paramètre initial de qualification,
non une garantie d'offre active. Le VPS, WF00/WF01, stop, simulation,
automatisation ChatGPT et profil V3 ne sont pas modifiés.
