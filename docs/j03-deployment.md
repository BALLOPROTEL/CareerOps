# J03 — Déploiement de la migration 002
Ne pas exécuter tant que PR et main exactes ne sont pas certifiées et que le propriétaire n'a pas validé la migration.
Préconditions : base 001, arrêt d'urgence actif pour tous les tenants, aucune écriture métier concurrente, sauvegarde récente du profil approuvé copiée hors VPS, SHA256 identique et déchiffrement vérifié. Le script ne peut vérifier que la copie serveur du digest ; le contrôle PC reste à la charge de l'opérateur.
```bash
sudo bash scripts/migrate-j03-vps.sh APPROVED_SHA PRE_BACKUP_SHA256
```
Le script ne modifie ni n8n, ni images, ni volumes, ni timer. Il prend le verrou de sauvegarde existant, installe le backup compatible 001/002, applique la migration transactionnelle comme propriétaire non-superuser et vérifie que les profils restent identiques. Il déclenche ensuite le service quotidien et vérifie readiness. Aucun profil ni annonce réelle dans Git.
Après migration : copier archive AGE hors VPS, vérifier digest et quatre membres, restaurer sur projet isolé avec script restore-new.sh, contrôler registre {1,2}, profil approuvé, permissions, WF00, arrêt d'urgence. Ne jamais démarrer n8n restauré. En cas d'échec, diagnostiquer ; ne pas relancer à l'aveugle ni supprimer les volumes.
La migration n'autorise aucun collecteur. Catalogue désactivé, egress et conditions d'accès à qualifier, pas de credentials ni d'envoi. Réserves J01 conservées. Qualification du noyau en CI ne signifie pas exploitation réelle.

## Incident permissions Git (17/12/2026)
Le propriétaire a reçu `fatal: .git/index: index file open failed: Permission denied` au git pull avant migration 002. Schéma 001, profil approuvé et readiness intactes. Cause probable : rafraîchissement de l'index par git status exécuté sous root pendant J02. Vérifier propriétaire/mode de .git/index et corriger uniquement le fichier concerné si nécessaire ; ne pas utiliser sudo git pull, chmod 777, git reset --hard ou supprimer l'index. Sur main certifiée antérieure, exécuter le script via sudo env GIT_OPTIONAL_LOCKS=0 bash ... pour inhiber l'actualisation facultative de l'index. Les scripts corrigés exécutent leurs vérifications Git comme careerops avec --no-optional-locks. Ne pas modifier le script certifié localement. Le contrôle réel du propriétaire reste à confirmer par retour terminal.
