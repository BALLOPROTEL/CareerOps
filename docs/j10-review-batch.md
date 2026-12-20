# J03–J05 / J10 — préparation privée de dossiers de revue

Le raccordement WF01 au pont HTTPS privé est déjà qualifié sur le VPS, avec
arrêt d'urgence actif. Cette tranche ne publie aucun workflow, n'étend pas les
ACL du pont et ne change aucun fichier déployé.

## Contrat fonctionnel

`prepare_review_batch(repository, offers)` s'exécute dans le futur service
Python de confiance, pas dans n8n. Il accepte jusqu'à 500 offres déjà analysées
par un adaptateur autorisé. Il ne collecte rien sur Internet, ne construit
aucune URL de requête, n'effectue ni réservation, ni écriture, ni envoi. Les
sources réelles restent désactivées.

Le contrôle agrégé strict des six champs de simulation précède les lectures
privées. Les profils qualification et documentaire approuvés déterminent
le classement et la composition des CV/messages. Le nombre de dossiers
préparés est limité à la capacité observée (maximum dix) ; ambiguïtés,
doublons, offres hors priorité et excédents restent sans documents. Les
empreintes, l'approbation des faits et les preuves utilisées dans le message
sont vérifiées. Toute invalidité ou changement d'état/profil observé annule
le résultat complet. Les contrôles sont observationnels, **pas** un verrou :
une future mutation doit encore recontrôler le stop et la réservation
atomiquement côté SQL. Le résultat privé ne doit pas être sérialisé vers n8n ;
seul `summary()` donne des compteurs et les valeurs zéro de cette opération,
sans profil, URL, CV, message, identifiant candidat ou secret.

## Recette et limites

- Tests unitaires : stop, quota, types invalides, compteur envoi non nul,
  doublons, ambiguïtés, limite, changement d'état/profil, faits non approuvés,
  empreintes et absence de données privées dans le résumé.
- J02 PostgreSQL CI : réutilise la recette réelle n8n → HTTPS → SQL sur tenant
  fictif. Une fois la branche review-only confirmée, le **harnais CI Python**
  enchaîne parse d'un flux Greenhouse fictif, qualification, déduplication,
  rendu PDF et message à partir des profils approuvés dans SQL ; vérifie
  les compteurs métier inchangés et les refus stop/quota.
- Ceci teste la chaîne de composants, pas un appel n8n au service de
  génération. Aucun nouvel endpoint, aucune permission accordée au lecteur
  et aucune écriture du workflow. Il reste à qualifier le transport privé
  de demande de revue, la source autorisée et l'intégration transactionnelle
  J05 sans envoi.
- La CI existante sur 20 dossiers fictifs et les tests de refus TLS/token,
  isolation, restauration et quota continuent à s'exécuter.

Aucune modification de la configuration réelle, du stop, du profil V3, de
l'automatisation ChatGPT, ou de la politique de bascule.

**Actualisation #42 (20/12/2026)** : 5/5 CI PR, 113 tests unitaires,
recette réelle n8n/HTTPS/SQL puis harnais de revue PASS, Sonar Quality Gate
et revue Codex orientée sécurité sans findings. Fusion sans déploiement.
Le contrat de transport candidat distinct est décrit dans
[j10-review-transport.md](j10-review-transport.md).
