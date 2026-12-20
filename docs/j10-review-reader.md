# J10 — identité SQL privée de composition (candidate)

## Séparation des responsabilités

Le lecteur `careerops_review_reader` n'est ni le lecteur du dashboard,
ni le lecteur du pont n8n. Il contient les droits de lecture du profil
documentaire approuvé : ces données privées ne doivent pas transiter
vers n8n, le navigateur, les journaux ou un service externe.
Seul le moteur Python de composition privé pourra utiliser cette identité,
après qualification distincte de son transport et de sa credential.

`scripts/provision-review-reader.sql` ne crée qu'un rôle NOLOGIN sans
secret et trois fonctions sans arguments liées au tenant du wrapper de
statut déjà qualifié. La base doit être careerops, schéma 004, tenant
arrêté en simulation et sans consentement live. Un rôle ou wrapper
préexistant provoque un refus de réconciliation. Aucun écrasement.

- `operator_review_status()` : les six indicateurs de simulation.
- `operator_review_profile()` : dernière version approuvée d'orientation.
- `operator_review_document()` : dernière version approuvée de CV.

Aucun argument de tenant, lecture directe de table, séquence, activité
dashboard, réservation, écriture, création de DB/schema/temp, appartenance,
grant option ou fonction métier générique n'est autorisé. Les deux lecteurs
existants et le rôle runtime ne peuvent pas appeler ces trois wrappers.
Les fonctions sont STABLE, SECURITY DEFINER, propriété de careerops_owner,
search_path fixé. La provision vérifie l'ACL effective avant COMMIT.

## Qualification proposée

Dans J02 uniquement, deux tenants fictifs approuvés, refus de provision
pour le tenant différent et de provision répétée. Lecture de chaque
projection comparée à sa source, refus SQLSTATE 42501 pour les accès
hors périmètre et les autres rôles. Le harnais n8n/HTTPS existant utilise
désormais les trois wrappers en transaction READ ONLY avec SET LOCAL ROLE
dans le cluster jetable ; cette recette ne qualifie pas une authentification
LOGIN réelle. Aucun changement de n8n métier, du pont ou du dashboard.

La restauration isolée recrée le rôle sans LOGIN ni secret avant pg_restore,
vérifie l'intégralité des trois wrappers, leur propriétaire, leur identité
tenant, leurs ACL et l'absence de droits supplémentaires. Une ancienne
archive sans wrappers conserve un rôle inerte sans CONNECT ni droits
métier. Une archive partielle est refusée ; ne pas démarrer n8n restauré
ni relancer un provisionnement sur une identité préexistante à l'aveugle.

Reste à qualifier : recette opérateur et restauration sur clone V3,
transport PostgreSQL TLS verify-full et HBA spécifiques, processus privé
et adapter DB-API, source autorisée, stockage des brouillons, rollback,
rotation des secrets. Aucun LOGIN réel, aucune modification live, aucune
réservation ni soumission. Simulation, arrêt actif et automatisation
ChatGPT existante maintenus.
