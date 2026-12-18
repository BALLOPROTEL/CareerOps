# J09 — Pilotage et observabilité

Tranche 1 : photographie agrégée en lecture seule via l'API SQL existante simulation_status, sans migration. Affiche jour de quota Europe/Paris, mode, arrêt d'urgence, plafond et réservations simulées. Le quota restant est borné à zéro si le plafond a été abaissé. Aucun compteur de réservation ne vaut preuve de candidature envoyée. Les taux d'automatisation, de soumission et de retour recruteur ainsi que les coûts non mesurés sont explicitement null. Aucun renseignement candidat, aucune écriture SQL, aucun contrôle de changement de mode. La vue est informative : seule la réservation transactionnelle décide de l'éligibilité réelle.

Le compteur des envois concerne CareerOps uniquement, pas l'automatisation ChatGPT existante.

## Tranche 2 — Interface opérateur privée

Le rendu HTML serveur `careerops/dashboard_web.py` affiche ces agrégats, le quota restant et son épuisement, les contrôles de sécurité et les mesures non disponibles. Le rendu est responsive, sans JavaScript, dépendance externe, formulaire, cookie, route d'écriture ou données personnelles. Le rendu offline `render_preview` est explicitement étiqueté aperçu non connecté. Ce n'est pas un accès au VPS.

Le handler indépendant `make_dashboard_handler` sert uniquement `GET /dashboard`, authentification HTTP Basic utilisateur `operator` et secret dédié (32 à 128 caractères URL-safe), sans passage de clé dans l'URL. Ne jamais réutiliser le token HTTP n8n. Les erreurs backend ou d'état invalide renvoient 503, sans valeur obsolète ni détail privé. Cache interdit, CSP restrictive incluant un hash du CSS et interdiction des scripts, connexions, formulaires et frames. Connexion DB via le scope de lecture dédiée J10 (#28). Aucune autorisation d'agir ne découle d'une observation.

Le handler n'est pas un service déployable tel quel. Avant exposition sur VPS : provisionner le LOGIN et la fonction à tenant fixe, orchestrer la préservation des privilèges dans les sauvegardes/restaurations, vérifier transport sécurisé, configurer service dédié non privilégié avec secret hors Git, réseau privé et egress restreint, accès navigateur uniquement sur tunnel SSH (bind loopback) ou TLS authentifié vérifié, tests de concurrence/indisponibilité et recette opérateur. Ne pas publier de port, modifier le mode, démarrer un workflow ni ajouter un connecteur à ce stade. Une authentification Basic ne protège pas un transport en clair.

Tests : HTTP local (refus authentification, écritures, corps, query tenant, double auth, fail-closed, quota et absence d'envois), Chromium desktop/mobile en CI avec la vraie interface authentifiée, vérification de la liaison HTTP vers PostgreSQL réel sur le tenant fictif J10. Alertes opérationnelles, mesures durables et preuves fournisseur, santé/budget, métriques des workflows n8n et recette VPS restent réservés.
