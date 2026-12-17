# Préparation VPS — J01 (non provisionné)

Cible initiale indicative : Linux Ubuntu 24.04 LTS, x86-64, 2 vCPU, 4 Gio RAM, 40–80 Gio SSD, région UE. Vérifier le prix total avec TVA, sauvegardes, renouvellement et limites de trafic. Une instance 2 Gio peut convenir au seul orchestrateur mais le navigateur Chromium est gourmand ; limiter la concurrence à 1 et mesurer la RAM. Passer à 4 vCPU / 8 Gio si les mesures l'exigent.

Aucun fournisseur choisi ni achat effectué. Pas de domaine obligatoire au premier démarrage : accès admin n8n via SSH tunnel ou VPN, bind local uniquement ; HTTPS et domaine pour les callbacks OAuth lorsque nécessaires.

## Checklist J01
- [ ] Choisir le VPS et créer un utilisateur d'administration non-root avec clé SSH.
- [ ] Tester le nouvel accès avant de désactiver le mot de passe/root ; firewall et mises à jour.
- [ ] Installer Docker Engine + Compose selon documentation officielle.
- [ ] Épingler des versions d'images supportées après vérification ; PostgreSQL non exposé, volumes persistants, clé de chiffrement n8n hors Git.
- [ ] Tester démarrage, redémarrage, healthchecks, limites de ressources.
- [ ] Sauvegarde chiffrée hors machine et test de restauration incluant la clé n8n.
- [ ] Configurer OAuth après validation des permissions et du callback ; aucun envoi réel.
- [ ] Documenter les coûts, le monitoring et le rollback.

Référence n8n : https://docs.n8n.io/deploy/host-n8n/install-options/install-using-docker-compose.md
