# J08 — Réconciliation des retours recruteurs

Tranche 1 : noyau local sur fixtures synthétiques. Identité exacte tenant/candidature/compte/thread et identifiant de message stable ; refus d'un événement non vérifié, d'un thread ambigu, d'une preuve absente, d'une transition incompatible ou d'un conflit de doublon. Le registre de test ne peut pas convertir une candidature simulée non envoyée en résultat réel. Les états des fixtures servent à tester les transitions du domaine, pas à déclarer une soumission. Le traitement ne lit aucun e-mail et n'écrit aucune donnée réelle.

Une demande explicite de disponibilité peut produire un brouillon non envoyé, uniquement à partir d'une date approuvée fournie par la fixture et d'un dossier déjà soumis dans le scénario de test. Salaire, entretien, pièces, engagements, demandes inconnues : intervention humaine. Aucune réponse automatique. Stop et mode simulation vérifiés, compteur de messages envoyés nul.

Restent : parseur de messages non fiables, authentification des preuves fournisseur, consentement et scopes Gmail, liaison avec les candidatures effectivement soumises, stockage SQL transactionnel, journal durable, reprise sur incident, politique de conservation et revue humaine. Le booléen verified est un attribut de fixture, jamais une preuve d'authenticité Gmail. Aucun déploiement.
