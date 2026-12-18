# J10 — n8n : première recette d'orchestration isolée (en qualification)

La CI exécute des workflows manuels non publiés avec l'image épinglée de Compose,
dans des conteneurs jetables sans réseau, sans accès à la DB métier, sans compte,
sans secret hôte, sans envoi et sans nœud Code. Les données sont entièrement
fictives. Elle teste le routage review-only et le refus explicite pour stop,
quota atteint, mode non-simulation, type invalide et compteur d'envoi non nul.
Les fixtures ne doivent **jamais** être importées dans le VPS ; la branche
autorisation ne change pas l'état du stop du système réel.

Ce test n'est pas encore le workflow métier : le prochain jalon consiste à faire
lire à n8n un contrat d'état du service Python de confiance, en lecture seule,
sur un réseau interne avec identité dédiée et aucun accès direct aux tables.
La réservation et les écritures restent atomiques dans PostgreSQL ; une décision
n8n ne suffit jamais à autoriser un effet externe. Recette intégrée du parcours
J03–J05 et de J10 requise avant déploiement. Aucun webhook public, aucun OAuth,
aucune activation planifiée et aucune modification de l'automatisation ChatGPT.
