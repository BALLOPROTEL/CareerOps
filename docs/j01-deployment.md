# J01 — infrastructure pilote (VPS provisionné, stack non déployée)

## Architecture et décisions
Ubuntu 24.04 LTS x86-64, 2 vCPU/4 Gio RAM minimum, 40 Gio NVMe. PostgreSQL 17.12-alpine3.25 dérivé en qualification et n8n 3.7.1 préversion en qualification uniquement (versions exactes ; vérifier disponibilité du registre, digest et avis de sécurité avant mise en production). n8n utilise un rôle PostgreSQL sans privilèges administratifs. Réseau DB interne, aucun port DB publié, interface n8n liée à 127.0.0.1, accès via tunnel SSH. Pas de socket Docker ni d'accès root pour n8n. Limites RAM, concurrence 1, logs rotatifs. Exécutions non sauvegardées par défaut, télémétrie et paquets communautaires désactivés. Pas de workflows, aucun OAuth ni envoi réel. L'accès sortant du conteneur n8n reste possible ; filtrage egress/SSRF et contrôle des adaptateurs à réaliser avant les workflows réels. Pas de garantie de sécurité absolue.

## Avant installation
1. VPS pilote Contabo Cloud VPS 4 commandé en UE, 4 vCPU/8 Gio, stockage 100 Go annoncé, Ubuntu 24.04 ; configuration et Docker confirmés par retours terminal. Aucun déploiement applicatif.
2. Sur Windows/WSL, générer une clé SSH Ed25519 si nécessaire. Ne jamais partager la clé privée. Créer un utilisateur admin non-root sur le VPS, installer sa clé publique, vérifier une seconde session avant tout changement SSH. Activer mises à jour de sécurité, pare-feu fournisseur + UFW (SSH autorisé avant activation). Ne pas ouvrir 5678/5432. Désactiver authentification SSH par mot de passe et root uniquement après vérification de l'accès de secours.
3. Installer Docker Engine et plugin Compose depuis dépôt officiel Ubuntu Docker (https://docs.docker.com/engine/install/ubuntu/), python3, git, curl et age. Le groupe docker équivaut à root : limiter son accès. Utiliser une clé de déploiement GitHub lecture seule et vérifier l'empreinte SSH de GitHub. Ne pas transmettre de secrets dans le chat.
4. Cloner le dépôt privé, checkout du SHA approuvé, vérifier Docker/Compose. Vérifier les avis de sécurité et digests des images au moment du déploiement. La CI valide la version déclarée, pas la sécurité future.

## Démarrage (sur le serveur, depuis la racine du dépôt)
**BLOQUÉ :** consulter [le suivi sécurité](j01-security-remediation.md). Ne pas exécuter ces commandes tant que les images exactes ne sont pas scannées/testées et figées, et qu'une version stable corrigée ou un pilote préversion en simulation n'a pas été explicitement validé. La recette de build ci-dessous est réservée à l'environnement de qualification ; le déploiement utilisera les images approuvées.
```bash
python3 scripts/init-env.py
sudo docker compose config --quiet
sudo docker compose build --pull postgres
sudo docker compose pull n8n
sudo bash scripts/scan-images.sh postgres
sudo bash scripts/scan-images.sh n8n
sudo docker compose up -d --no-build --wait --wait-timeout 360
curl -fsS http://127.0.0.1:5678/healthz/readiness
sudo docker compose ps
```
Ne pas afficher la sortie de docker compose config (contient les secrets). .env est privé et ignoré par Git ; les utilisateurs privilégiés de Docker peuvent lire les variables des conteneurs. Ne jamais regénérer la clé sur un volume existant. Ne pas utiliser docker compose down -v en production.

Depuis le PC (PowerShell ou WSL) : ssh -N -L 5678:127.0.0.1:5678 utilisateur@IP_DU_VPS ; puis http://localhost:5678 dans Chromium/Chrome. Laisser le tunnel ouvert. Créer le compte propriétaire n8n avec mot de passe unique et MFA si disponible. Cookies sécurisés conservés ; si le navigateur refuse le cookie local, utiliser un accès HTTPS configuré, ne pas exposer HTTP. Aucun webhook public. OAuth futur : configurer une URL HTTPS stable et la protection d'accès avant activation.

## Sauvegarde/restauration
Générer une identité age sur une machine de confiance distincte, garder la clé privée hors VPS, transmettre seulement le destinataire public. Depuis le VPS :
```bash
bash scripts/backup.sh 'age1...' /chemin/prive/backup-UTC.age
```
Le script arrête temporairement n8n, sauvegarde DB, volume n8n et .env (clé d'encryption comprise), chiffre puis redémarre le service même en cas d'erreur. L'espace temporaire privé contient brièvement du clair : prévoir un espace temporaire chiffré ou tmpfs de taille adaptée via TMPDIR, vérifier espace disque ; aucune donnée réelle lors des tests CI. Transférer le fichier chiffré vers stockage indépendant, vérifier copie et planifier sauvegardes quotidiennes avec politique de rétention. Ne pas considérer le snapshot du fournisseur comme l'unique sauvegarde.

Restauration : sur environnement isolé, utiliser bash scripts/restore-new.sh BACKUP.age AGE_IDENTITY careerops-restore-test /chemin/prive/restore.env. Le script refuse un projet existant, vérifie les membres d'archive, restaure DB et fichiers, ne démarre pas n8n (risque d'activer des workflows). Revoir les workflows et leurs autorisations avant tout démarrage. La CI utilise uniquement des données fictives. Les volumes, conteneurs et clés de CI sont détruits à la fin ; jamais sur le serveur de production.

## Critères J01 encore à prouver sur VPS
- Accès SSH sécurisé, pare-feu et vérification externe que 5432/5678 ne sont pas accessibles.
- Healthchecks, rôle DB, redémarrage, limites RAM et disque, surveillance.
- Sauvegarde indépendante chiffrée, restauration chronométrée sur environnement isolé.
- Validation des images et vulnérabilités ; documenter les exceptions et corriger les bloquants.
- Aucun envoi réel ; ChatGPT reste seul émetteur jusqu'à migration autorisée.

CI locale/runner ≠ preuve du VPS. VPS acheté et initialisé ; stack non déployée à ce stade.
