# SmartRecruiters: extension de la revue privée

Périmètre opérateur du 28 décembre 2026: consultation publique uniquement des
flux de Sopra Steria (SopraSteria1), Inetum (Inetum2), Devoteam (Devoteam) et
Talan (Talan). Aucun accès aux candidatures, aucun POST externe et aucune
transmission du profil. Les règles de revue, le quota et l'arrêt du système réel
demeurent inchangés.

Le collecteur indépendant utilise deux recherches fixes en France
(`production applicative` et `DevOps`), pages complètes bornées, et au plus
12 fiches distinctes par entreprise, selon la pertinence métier et la localisation.
Ce n'est pas un inventaire exhaustif de toutes les offres de ces entreprises.
Seuls les instantanés issus de réponses publiques, TLS vérifié, contrôle négatif
d'egress et recomposition indépendante des reçus sont présentés. L'opérateur
approuve ensuite le lot exact dans le dashboard avant génération.

Le worker SmartRecruiters est **optionnel**. Il écrit un fichier séparé et
ne reçoit ni candidature ni données personnelles. Le worker Lever et ses
instantanés restent opérationnels si SmartRecruiters est absent ou refusé.
Le service hôte distinct se configure exclusivement par le propriétaire du VPS
avec une IPv4 publique vérifiée et une restriction réseau systemd dédiée.
Le canal distant limité à la mise à jour de l'image de revue n'est pas autorisé
à installer cette unité ou modifier les règles réseau de l'hôte.

Recette hors ligne: `python3 -m unittest discover -s tests -p test_smartrecruiters_public.py -v`.
La CI générale exécute aussi ces tests. Après qualification de l'image et
installation explicite de l'unité: demander une collecte depuis le dashboard,
vérifier les nouvelles sources, la conservation des CV existants, les erreurs
éventuelles et l'absence de toute écriture métier ou d'envoi.
