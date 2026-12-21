# J10 — cohabitation des deux images exactes (CI uniquement)

Baseline #52 fusionnée et certifiée : `48ed5e0c1fd4056a926c1533fe4d87cc5f876f6b`.
PR 6/6 PASS, 173 tests, Sonar Quality Gate PASS (couverture 0,0 % non
instrumentée), revue de code Codex sans constat ; push 6/6 PASS.

## Recette proposée

- Construire, scanner et smoke-tester les deux archives sur le même runner.
  Conserver rapport Trivy, identité/version scanner, source, image.id,
  manifestes et empreintes pour le pont de statut comme pour la revue.
  Recharger les archives exactes après contrôle de la révision, du
  manifeste et de l'inventaire de source ; aucun rebuild après scan.
- Conserver les dix sondes HTTPS et les six clients n8n natifs de #52
  avant de démarrer le pont de statut. Puis cohabitation réelle des
  deux candidats avec PostgreSQL jetable : même réseau app interne,
  réseau DB interne distinct, trois IP DB fixes, aucun port publié,
  montages stricts RO, UID 10001/10002, pas de route par défaut.
- Deux identités SQL synthétiques SCRAM dédiées et HBA /32. Refus HBA
  des deux secrets corrects présentés depuis l'autre service, aucune
  extension de grant. Retour NOLOGIN et destruction du clone.
- Deux jetons HTTP et deux CAs indépendants : GET statut exact, POST
  revue sans corps, refus croisés jetons/CAs. Arrêt actif avec quota
  disponible, revue seule autorisée, quota épuisé, arrêt restauré.
  Après la réservation synthétique déjà qualifiée par #52, la limite
  du clone est temporairement 2 puis revient à 1 ; aucun autre
  changement ni nouvelle réservation invoquée par la recette.
- Empreintes métier strictement identiques autour de chaque paire
  de requêtes et refus ; compteurs exacts, aucun envoi.

Sept tests purs locaux (manifestes, cas de refus, état/empreintes,
compilation des sondes) à confirmer dans CI ; compilation Python et
syntaxe Bash localement vérifiées. Docker non disponible localement.
La preuve exige la CI intégrée réelle des deux images et Sonar/revue
du head exact avant fusion.

## Réserves

Cette tranche qualifie la cohabitation des deux services et leur
séparation SQL/HTTPS via clients indépendants, **pas** encore le
workflow n8n conjoint avec deux credentials chiffrées. La prochaine
tranche doit importer et vérifier les deux credentials dans un
n8n jetable inactif, exécuter manuellement le statut puis la revue
uniquement si le statut autorise, et prouver le branchement arrêté,
quota, erreurs d'authentification/TLS, absence d'écriture. La lecture
du statut ne constitue jamais une autorisation métier ; la revue
revalide indépendamment ses contrôles.

Aucun service VPS, workflow métier, rôle de production ni connecteur
modifié ; dernier état opérateur du 20/12 : simulation, stop actif,
WF01 non publié, zéro envoi, automation ChatGPT conservée. Revue
spécialisée Codex Security indisponible, couverture Sonar non
instrumentée, persistance, charge, provenance, stockage privé,
restauration du transport et déploiement opérateur restent réservés.

## Première analyse Sonar

Le head initial `f209c8c52bf23f3bfe4d966035f3dd39d49bcb07` a reçu une alerte « Credentials should not be hard-coded » sur la chaîne Python contenant la sonde SQL (Security Rating C, gate échoué). Aucun secret réel ni littéral de mot de passe n'y figurait, mais les sondes sont extraites en fichiers Python analysables, avec validation runtime et réseau avant le refus HBA, contrôle de format du secret éphémère reçu uniquement par stdin. Aucun masquage ni acceptation de l'alerte. Nouvelle qualification complète obligatoire.
