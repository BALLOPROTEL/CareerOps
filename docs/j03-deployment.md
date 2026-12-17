# J03 — Déploiement de la migration 002
Ne pas exécuter tant que PR et main exactes ne sont pas certifiées et que le propriétaire n'a pas validé la migration.
Préconditions : base 001, arrêt d'urgence actif pour tous les tenants, aucune écriture métier concurrente, sauvegarde récente du profil approuvé copiée hors VPS, SHA256 identique et déchiffrement vérifié. Le script ne peut vérifier que la copie serveur du digest ; le contrôle PC reste à la charge de l'opérateur.
```bash
sudo bash scripts/migrate-j03-vps.sh APPROVED_SHA PRE_BACKUP_SHA256
```
Le script ne modifie ni n8n, ni images, ni volumes, ni timer. Il prend le verrou de sauvegarde existant, installe le backup compatible 001/002, applique la migration transactionnelle comme propriétaire non-superuser et vérifie que les profils restent identiques. Il déclenche ensuite le service quotidien et vérifie readiness. Aucun profil ni annonce réelle dans Git.
Après migration : copier archive AGE hors VPS, vérifier digest et quatre membres, restaurer sur projet isolé avec script restore-new.sh, contrôler registre {1,2}, profil approuvé, permissions, WF00, arrêt d'urgence. Ne jamais démarrer n8n restauré. En cas d'échec, diagnostiquer ; ne pas relancer à l'aveugle ni supprimer les volumes.
La migration n'autorise aucun collecteur. Catalogue désactivé, egress et conditions d'accès à qualifier, pas de credentials ni d'envoi. Réserves J01 conservées. Qualification du noyau en CI ne signifie pas exploitation réelle.
