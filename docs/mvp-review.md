# Priorité MVP : dix offres, dix CV, zéro envoi

Décision produit du 21/12/2026 : gel des évolutions non indispensables.
L'objectif n'est plus un nombre de PR ou de tests mais un parcours opérateur
utilisable. Ne pas ajouter de fournisseur, d'envoi, de portail automatisé,
de nouvelle infrastructure ni de fonctionnalité hors de ce parcours.
Les corrections bloquantes de sécurité ou de conformité restent nécessaires.

## Critères de réception (premier lot réel, non encore exécuté)

1. Depuis un environnement isolé restauré avec le profil documentaire V3
   approuvé, obtenir uniquement les offres encore ouvertes de sources
   expressément approuvées, récentes, vérifiées et au réseau qualifié.
2. Appliquer le moteur existant au lot combiné : qualification réelle,
   déduplication, capacité restante, garde de simulation et profil V3.
   Pour le lot réel, la revue humaine doit fournir la liste explicite des
   identités `(source, external_id)` retenues (1 à 10). Les flux complets
   restent intacts ; aucun doublon/ambiguïté détecté dans le lot complet
   ne devient admissible par simple exclusion de l’autre annonce. Le score,
   la capacité restante et l’arrêt restent contraignants ; aucun remplacement
   automatique d’une offre refusée.
   Si moins de dix offres admissibles, afficher le nombre réel et la cause,
   compléter les sources autorisées ensuite ; ne pas créer de fausses offres.
3. Générer les CV PDF et les messages à partir des seuls faits approuvés.
   Vérifier dix PDF lisibles, adaptés au poste, liés au bon intitulé et au bon
   employeur ; faire une revue humaine du lot, notamment ancienneté/contrat,
   disponibilité, compétences exigées mais non prouvées et doublons.
4. Ouvrir la page de revue locale authentifiée `/dashboard/revue` :
   offres, lien original, CV téléchargeable, message, état « à relire ».
   Vérifier les dix liens PDF et les refus sans authentification.
5. Contrôler les empreintes des données métier avant/après, préserver les
   compteurs : zéro nouvelle réservation, zéro candidature transmise,
   zéro envoi SMTP, aucun WF01 publié ; conserver l'automatisation ChatGPT.
6. Fermer la session temporaire et détruire le clone, sans exporter de
   données privées dans Git, les journaux CI ou une page publique.
   Les CV éventuellement téléchargés par l'opérateur restent privés.

Pour cette première réception, le lot est en mémoire uniquement ; la primitive d’archive #57 reste disponible séparément, mais n’est pas branchée au dashboard.

Le code de la revue est hors du service de production, dans
`scripts/mvp_review_dashboard.py`. Il réutilise le style du dashboard et les
fonctions existantes d'admission/qualification/génération. Il ne modifie pas
les privilèges SQL du dashboard, ne fait pas d'acquisition réseau et ne crée
aucun fichier documentaire en clair. Il ouvre un port loopback éphémère
authentifié pendant la session ; après trente minutes les lectures sont
refusées, l'opérateur doit fermer le serveur. Les téléchargements explicites
créent des fichiers privés dans le navigateur. Ce n'est pas le dashboard
dynamique déployé, qui reste intact ; ce n'est pas un service permanent.

## Recette unique, dans le clone uniquement

- Attendre la certification des commits exacts #57 et du MVP et une preuve
  opérateur fraîche. Restaurer la sauvegarde qualifiée dans un clone privé,
  confirmer le profil V3 et les empreintes, réseau de DB interne et
  no-egress pour les services de revue, aucun connecteur expéditeur ni n8n
  restauré démarré. Utiliser uniquement le lecteur de revue TLS/READ ONLY
  du clone, avec HBA et identifiants propres à ce clone.
- L'arrêt actif de la production interdit actuellement même la préparation
  documentaire. **Ne pas lever le stop sur le VPS live.** Si le clone
  jetable est autorisé pour la recette, l'opérateur peut rendre admissible
  la simulation uniquement dans ce clone, après démonstration de l'absence
  de canal sortant. Restaurer l'arrêt et vérifier les empreintes; si ce
  prérequis n'est pas établi, refuser la génération.
- Pour chaque source, vérifier le lien de l'employeur vers le board, les
  conditions de consultation et l'usage GET officiel; qualifier le réseau
  de collecte séparément. Préparer le catalogue privé avec les entrées
  autorisées, les snapshots JSON exacts et les décisions d'approbation
  distinctes avec empreintes et timestamps UTC. Ne jamais approuver une
  source dans la routine qui l'acquiert. Respecter les limites actuelles
  (24 h par snapshot, 30 j de vérification, 500 offres cumulées).
- Utiliser le scope issu de `review_connection_factory` et
  `make_review_scope` **du clone** avec CA vérifiée, rôle
  `careerops_review_reader`, source IP exacte et tenant approuvé. Le
  harnais opérateur de restauration/provision TLS déjà qualifié doit fournir
  ces valeurs/identifiants privés ; ne jamais les copier dans la commande,
  le chat ou le dépôt.
- Appeler la primitive dans ce harnais (valeurs ci-dessous déjà fournies par
  l'opérateur, aucune valeur codée en dur ni auto-approbation) :

```python
from scripts.mvp_review_dashboard import build_mvp_review_server

# scope_clone : scope TLS/READ ONLY existant dans le clone.
# approved_inputs : liste de (catalog_raw, snapshot_raw, approval_raw),
#                   approuvés séparément, depuis les entrées privées.
# selected_ids : sélection humaine distincte, identités exactes des offres
#                admises (source, external_id), pas les titres ni les URLs.
# review_password : nouveau secret dédié, transmis hors logs.
with build_mvp_review_server(scope_clone, approved_inputs, review_password,
                             selected_ids=selected_ids,
                             documentary_version=3, port=0) as review:
    # Seulement le port local, aucun secret ni donnée métier.
    print(f"http://127.0.0.1:{review.server_port}/dashboard/revue", flush=True)
    review.serve_forever()
```

  Navigateur de l'opérateur sur le même poste, ou tunnel SSH vérifié avec
  exactement le même port local. Aucun port public. Ne pas partager les
  identifiants ou l'URL de revue avec des tiers. Fermer la session après
  réception, éventuellement avant expiration.

Ce runbook identifie les paramètres concrets nécessaires à la recette
opérateur; il n'est pas une commande VPS à exécuter aveuglément. Le
lanceur d'environnement clone et les entrées privées doivent être préparés
et vérifiés avant cette étape. L'ancien tableau de bord live ne reçoit
pas les documents personnels.

## Sources candidates (recherche publique du 21/12/2026)

Consulter d'abord les deux boards Lever ci-dessous. Les pages originales
donnent des pistes, pas dix offres admises ni une autorisation réseau.
La validation et l'activation dans le catalogue privé restent distinctes.

| Employeur | Page carrière / board candidat | Exemples trouvés |
|---|---|---|
| Theodo | [Carrières](https://www.theodo.com/carriere) · [Lever](https://jobs.lever.co/theodo) | [Cloud Engineer](https://jobs.lever.co/theodo/a108423d-cbb4-4d73-a1e1-967a49d1575b), [SRE Run](https://jobs.lever.co/theodo/516ebce2-6d31-4987-9e85-fa23cb243d72), [DevOps](https://jobs.lever.co/theodo/32a60ebe-366a-4ccc-a6aa-5bf7e8211618), [SRE](https://jobs.lever.co/theodo/48b3fb1c-deef-492e-bd25-1decdc921144) (vérifier le recoupement des annonces) |
| SFEIR | [Carrières](https://www.sfeir.com/carrieres/offres-emploi/) · [Lever](https://jobs.lever.co/sfeir) | [Cloud Engineer GCP Paris](https://jobs.lever.co/sfeir/06d752b2-5c13-48c1-bba2-12c6bf359a78), [Cloud/DevOps Toulouse](https://jobs.lever.co/sfeir/36426a40-969e-42d4-93d1-21eee32df154) |
| Proton | [Carrières](https://proton.me/careers) · [Greenhouse](https://job-boards.greenhouse.io/proton) | [SRE Infrastructure](https://job-boards.greenhouse.io/proton/jobs/4848439101), [DevOps Platform](https://job-boards.greenhouse.io/proton/jobs/4953832101), [DevOps](https://job-boards.greenhouse.io/proton/jobs/4826396101) |
| Mirakl | [Greenhouse](https://job-boards.greenhouse.io/mirakllabs) | [Data SRE Paris](https://job-boards.greenhouse.io/mirakllabs/jobs/6288377004) (expérience 2–5 ans à examiner) |

Attention : certains liens Proton et CAPFI renvoient aujourd'hui vers
`job-boards.eu.greenhouse.io`, hors des hôtes Greenhouse acceptés
par le registre actuel. Ne pas remplacer le domaine, suivre un redirect
interdit ou modifier le contrôle pour forcer le passage. Priorité aux
sources Lever compatibles réellement approuvées ; les autres restent
bloquées jusqu'à décision explicite et qualification du fournisseur.
Ippon GCP impose des certifications à contrôler et la localisation n'est
pas claire : ne pas le compter pour atteindre artificiellement dix.

## Preuves attendues

Les tests unitaires et la recette CI exécutent dix vrais rendus PDF de
profils/offres fictifs, le parcours HTTP local, l'authentification,
la liste et les dix téléchargements. Un premier lot réel est accepté
uniquement après la recette opérateur sur V3, la consultation visuelle et
la vérification des preuves; le succès CI ne compte pas comme dix
candidatures réelles ni dix CV personnels.
