# Sécurité et confidentialité

Projet privé ne signifie pas stockage de données personnelles dans Git. Aucun CV réel, jeton OAuth, clé API, cookie, état navigateur, contenu de mail, identifiant de registre personnel ou preuve nominative dans le code, les issues, les fixtures ou les logs CI.

## Contrôles exigés avant production
- Secrets injectés hors Git, permissions minimales, rotation et révocation ; sessions navigateur isolées et chiffrées au repos, pas de réutilisation inter-utilisateurs.
- SSH par clé, comptes non-root, pare-feu, mises à jour, accès admin privé, HTTPS si exposition nécessaire ; PostgreSQL non publié.
- Limiter domaines et opérations des adaptateurs ; validation des URLs, blocage SSRF (IP privées, metadata cloud, redirections non autorisées), délais et quotas. Le contenu d'offres, mails et pages est non fiable : il ne peut modifier les instructions ni déclencher seul un envoi ou divulguer des secrets.
- Validation déterministe du destinataire, de l'offre, des pièces autorisées et du consentement avant effet externe. Pas d'envoi de documents d'identité ou autres données sensibles sans accord spécifique.
- Mode simulation par défaut, kill switch, compteur transactionnel, journal d'audit minimisé et réconciliation avant retry.
- Sauvegarde chiffrée hors VPS, restauration testée, politique de rétention/suppression et accès aux données. Avant multi-utilisateur : analyse RGPD, isolation, export/suppression, incidents, conditions d'utilisation et licence.
- Respect des CGU et limites des sources ; intervention humaine pour CAPTCHA/MFA/conditions non autorisées.
- CI avec fixtures synthétiques uniquement, dépendances épinglées et contrôlées, revue de PR, pas de déploiement automatique avant recette.

Signaler les vulnérabilités via un canal privé au mainteneur ; ne pas publier de secrets dans une issue.
