# J10 — image privée de composition (candidate CI uniquement)

L'image est distincte du pont de statut (UID/GID 10001, port 8443).
Elle utilise 10002:10002 et l'entrypoint privé #49 (port 8444 proposé).
Pas de publication, de démarrage automatique, de déploiement VPS,
de création de rôle, d'acquisition ou de soumission.

## Construction et chaîne de preuve

- linux/amd64, base Alpine verrouillée au digest déjà qualifié par le pont.
  Paquets Python 3, psycopg2, ReportLab et DejaVu via dépôts APK signés,
  mise à jour au build : les versions de paquets sont donc **résolues au
  moment de la CI**, pas un rebuild bit-à-bit reproductible.
- Contexte temporaire limité au Dockerfile et aux 27 modules explicitement
  énumérés par le script. Aucun profil, fixture, secret, configuration
  utilisateur, workflow, archive ou dépôt complet dans l'image.
- Correspondance des chemins de polices avec le moteur documentaire existant ;
  aucune retouche moteur ni changement du profil V3.
- Vérification de l'architecture, UID/GID et entrypoint, inventaire APK.
  Trivy verrouillé au digest déjà utilisé, scan de l'archive exacte hors
  Docker socket, présence des quatre paquets dans le rapport OS, refus
  HIGH/CRITICAL sans exception. L'artefact privé est conservé sept jours
  uniquement si scan et smoke réussissent ; SHA256 de l'archive, image ID,
  digest base, SHA source, empreintes des modules et inventaire APK.
  Rapport JSON validé intégral, identité/digest/version du scanner,
  horodatage UTC, arguments exacts et manifeste SHA256 de l'ensemble
  conservés avec l'archive après vérification ; pas de rescan implicite.
  Pas de push registry ni déploiement ; revalider la fraîcheur du scan
  avant toute future recette opérateur.
- Workflow dédié, permissions GitHub contents:read, actions épinglées,
  aucun secret requis ni workflow précédent modifié.

## Smoke CI

Deux réseaux Docker internes et jetables, aucune publication ni route
par défaut, IPv4 distinctes. La source DB est une destination inutilisée ;
**pas de connexion PostgreSQL ou TLS HTTP** dans cette tranche.
Le vrai code runtime contrôle son UID/GID, rootfs RO, NNP, cinq ensembles
de capacités, trois montages RO et tous les fichiers, IP locales et
sélection de route source. L'admission utilise un lot exclusivement
fictif calculé à la date UTC de la CI et l'approbation séparée.

La génération réelle d'un CV PDF déterministe d'une page avec polices
Unicode incorporées et d'un message, à partir de la fixture publique
existante et d'un dépôt de lecture simulé, est contrôlée en mémoire ;
aucun contenu de CV dans le journal ou l'artefact. Tests négatifs :
root, rootfs inscriptible, variable PG, montage inscriptible, mode de
fichier non privé et approbation refusée. Pour le montage inscriptible,
les trois répertoires et leurs fichiers exacts restent présents ; seul
approval perd son drapeau RO, observé séparément. Contrôles positifs
avant/après avec les mêmes trois montages, réseau none ; mode du token
explicitement vérifié pour le second cas négatif. L'entrypoint réel doit retourner
1 et une seule erreur générique pour une approbation négative. Suppression
des réseaux, aucun endpoint persistant.

Limites proposées pour smoke : 256 Mio sans swap, 1 CPU, 32 PID, core dumps
désactivés. Ce ne sont pas des plafonds de charge métier qualifiés.
L'absence de route par défaut et la lecture seule restent distinctes de
la sécurité de l'hôte et de l'étanchéité des pairs, comme indiqué dans
le contrat runtime. La recette J02 existante (processus distincts) reste
obligatoire et inchangée.

## Portes restantes

1. Première CI PR #50 6/6 PASS, run Review image 50692798971 : construction
   réelle, scan sans HIGH/CRITICAL, rendu PDF/message réel. Revue Codex :
   deux P2 (faux positif possible du test du montage approval, rapport
   de scan non archivé). Correctifs ciblés ci-dessus ; requalification et
   revue du nouveau head obligatoires, puis CI post-fusion. Docker non
   disponible dans l'environnement de travail local.
2. Exécution de cette image exacte avec PostgreSQL synthétique isolé, TLS
   verify-full, source /32, HBA de refus, identité SQL minimale et
   n8n jetable ; refus des mauvais secrets/CA/stop, reprise, charge,
   fraîcheur et absence de modification métier.
3. Recette opérateur sur clone externe, rollback, protection et rotation
   des secrets/montages, restauration de transport, provenance réelle,
   supervision. Aucun déploiement avant ces preuves.

Stop actif, simulation, WF00, WF01 non publié, zéro envoi, sept sauvegardes
historiques et automatisation ChatGPT préservés ; aucune bascule autorisée.
