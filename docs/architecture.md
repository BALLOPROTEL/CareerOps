# Architecture cible

## ADR-001 : monolithe modulaire + orchestration externe
Statut : proposé J00. Démarrer avec Docker Compose, n8n pour l'orchestration interne et PostgreSQL pour l'état durable. Service métier Python (API FastAPI envisagée), moteur de génération PDF et adaptateurs d'envoi. Playwright exécuté dans un worker isolé, TinyFish en option pour les parcours explicitement autorisés ; Gmail OAuth pour les canaux publiés. Pas de Kubernetes ni de Redis en V1 tant que la charge ne le justifie pas.

```mermaid
flowchart TD
    N[n8n - planification] --> A[API métier]
    S[Sources emploi autorisées] --> A
    A --> D[(PostgreSQL - état durable)]
    A --> Q[Qualification et contrôle CV]
    Q --> G{Autorisation et canal}
    G -->|Email| M[Gmail]
    G -->|Portail permis| B[Worker navigateur]
    G -->|Blocage| H[File intervention humaine]
    M --> E[Réconciliation preuves]
    B --> E
    E --> D
    D --> R[Projection Google Sheets et rapport]
```

## ADR-002 : frontières et données
La logique métier (quota, déduplication, états, règles d'autorisation et classification) ne dépend pas de n8n. PostgreSQL est la source de vérité cible ; Sheets reste une projection et le registre de référence durant la migration. Toute opération persistante porte un tenant_id, même en mode mono-utilisateur. Les accès inter-tenants et la gestion des identités devront être vérifiés avant toute ouverture.

Entités proposées : tenant, profil versionné, offre, candidature, tentative, preuve, action recruteur, événement audit, outbox. Contrainte unique (tenant_id, source, référence) et alias de déduplication inter-sources ; clé de réservation transactionnelle avant soumission, quota journalier atomique. Stockage des documents hors Git ; métadonnées et empreintes dans la base.

États distincts : découverte, préparation, à compléter, réservation, soumission incertaine, envoyée, reçue, non distribuée, refusée. Une erreur réseau après effet externe entraîne une réconciliation manuelle/automatique, pas un retry aveugle.

## ADR-003 : migration
Importer l'historique en lecture seule et comparer les références normalisées, préparer les dossiers en shadow mode, vérifier la parité, réaliser un pilote approuvé. Un seul émetteur actif par utilisateur. Suspendre explicitement l'ancien émetteur uniquement au moment de la bascule validée ; prévoir rollback sans doublon et réconciliation des tentatives en vol.

## ADR-004 : licence et multi-utilisateur
n8n Community convient au prototype personnel sous réserve de ses conditions. Ne pas présumer qu'une offre SaaS ou la manipulation de credentials des clients est couverte. Avant d'ouvrir à des tiers, obtenir une clarification écrite/accord de licence adapté, ou remplacer n8n par un ordonnanceur métier. L'interface n8n n'est jamais exposée aux utilisateurs finaux.

Références : https://support.n8n.io/article/can-i-use-your-license-for-my-use-case ; https://github.com/n8n-io/n8n-docs/blob/main/docs/n8n-community-license/license-faq.md ; https://playwright.dev/docs/auth .
