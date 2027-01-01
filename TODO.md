# TODO – polytronic-target-display

Audit du 01.01.2027, sur le commit `3899ae4`.

- **Testé** : reproduit avec le code actuel sur une base MariaDB jetable.
- **Lu** : constaté dans le code, pas encore reproduit.

## Priorité 1 – Données fausses, perdues ou exposées

- [x] **Tirs attribués au mauvais tireur** – `database/writer.py:156` (testé)
  - Problème : un `_PRCH` avec un numéro inconnu (`_NAME` manqué) ne crée pas de programme, et les tirs suivants vont au tireur précédent.
  - Correction : créer le tireur sans nom s'il n'existe pas. Si l'INSERT échoue quand même, mettre `programm_id` et `series_id` à `NULL` dans `current`.
- [x] **Dates de naissance publiques** – `database/reader.py:288`, `server/templates/statistics.html` (testé)
  - Problème : `/api/shooters/name/all` renvoie toute la table `shooters` sans login, et `/statistics/<id>/<date>` affiche la date de naissance et la société.
  - Correction : ne sélectionner que `id`, `shooter_number` et `name` (garder cet ordre, `statistics.js` lit `item[0]` et `item[2]`), et réserver le profil complet aux admins.
- [x] **Programmes terminés réécrits** – `database/writer.py:150` et `:189` (testé)
  - Problème : le `_PRCH` suivant écrase l'heure de fin et peut proposer un ancien programme à la compétition active. `start_serie` rappelle `serie_finish` de la même façon.
  - Correction : ne terminer un programme ou une série que si `end_time IS NULL`.
- [ ] **Arme jamais enregistrée** – `listener.py:113` (testé)
  - Problème : `start_programm` reçoit `None`, car l'emplacement de l'arme dans les paquets n'est pas connu. Les catégories par arme n'acceptent donc personne automatiquement.
  - Le champ 13 du `_PRCH` n'est **pas** le bon : il a été essayé (`fa6caf2`), puis retiré (`1932034`).
  - [ ] Enregistrer tous les paquets bruts d'un même programme tiré avec deux armes différentes, puis comparer les champs qui changent
  - [ ] Si aucun champ ne correspond, laisser un admin choisir l'arme du programme
- [x] **Relancer le script SQL efface les données** – `database/src/create_structure.sql` (testé)
  - Problème : les `DROP TABLE` suppriment tout, puis le script plante sur `INSERT INTO weapons` (ligne 123). `users` est aussi supprimée (ligne 243), malgré le commentaire de la ligne 240.
  - Correction : retirer les `DROP TABLE`, utiliser `INSERT IGNORE` pour les armes, et mettre les futurs changements de schéma dans des scripts de migration.

## Priorité 2 – Robustesse du listener et de la base

- [ ] `listener.py:64` et `:89` : une ligne mal formée (`_SHOT;abc;…`) coupe la connexion. Intercepter toutes les erreurs par ligne et les logger (testé)
- [ ] `listener.py:129` : `except IndentationError` est une faute de frappe pour `IndexError` (lu)
- [ ] `listener.py` : ajouter `SO_KEEPALIVE` ou `settimeout` contre les connexions à moitié mortes (lu)
- [ ] `listener.py:12` : ajouter `.strip()` aux IP, sinon `127.0.0.1, 192.168.1.100` rejette la deuxième (lu)
- [ ] `listener.py:75` : utiliser `csv.QUOTE_NONE`, car un nom qui commence par `"` décale les champs (lu)
- [ ] `database/connection.py` : avec 5 requêtes ou plus en continu, le pool de 5 connexions sature et des tirs sont perdus. Attendre et réessayer, et réserver une connexion au listener. Aucune perte avec 30 écrans simulés à fréquence normale (testé)
- [x] `database/writer.py:150` : terminer la série en cours avant le programme, sinon un `_SUBT` manqué compte 0 dans le total (testé)
- [x] `database/writer.py:181` : remettre `series_id` à `NULL` au début d'un programme, sinon l'écran montre les tirs du tireur précédent jusqu'au `_GRPH` (testé)
- [ ] `create_structure.sql` : enlever le nom de la base écrit en dur. Déjà fait dans `database/writer.py` (lu)
- [x] `database/writer.py:126` : `write_shooter` remplit un nom vide mais garde un nom existant, pour ne pas écraser une correction faite par un admin
- [ ] `database/writer.py` : un `_GRPH` reçu après un `_PRST` sans nouveau `_PRCH` s'ajoute encore au programme terminé, donc au tireur précédent (lu)

## Priorité 3 – Sécurité et déploiement

- [ ] `server/app.py:30` : définir `MAX_CONTENT_LENGTH`, environ 21 Mo pour garder les uploads du diaporama. Un POST anonyme de 60 Mo est lu en entier aujourd'hui (testé)
- [ ] `server/app.py` : ajouter les en-têtes `Content-Security-Policy`, `X-Frame-Options` et `X-Content-Type-Options` (lu)
- [ ] `server/app.py` : refuser de démarrer si `SECRET_KEY` vaut encore `change_me` (lu)
- [ ] `create_admin.py:21` : passer le mot de passe minimum de 4 à 12 caractères (lu)
- [ ] `server/routes/admin.py:871` : passer le logout en POST avec jeton CSRF (lu)

- [ ] `.env` : mettre `SESSION_COOKIE_SECURE = true` si le site passe en HTTPS
- [ ] `main.py:12` : remplacer `logging.NOTSET` par `INFO` (lu)
- [ ] `docker-compose.yml` : ajouter un volume pour `server/static/uploads`, sinon les images du diaporama sont perdues quand le conteneur est recréé (lu)
- [ ] `docker-compose.yml` : définir `TZ: Europe/Zurich`. Le conteneur est en UTC, donc les heures de fin ont 1 à 2 h de retard (UTC vérifié dans le conteneur)
- [ ] Reconstruire l'image Docker : le conteneur actuel est plus ancien que le code et utilise le serveur de développement Flask

## Priorité 4 – Bugs visibles

- [ ] `server/routes/default_routes.py:89` : `/login` renvoie une erreur 405 à l'envoi. Rediriger vers `/admin/login` (testé)
- [ ] `server/routes/statistics.py` : renvoyer 404 au lieu de 500 pour un programme inexistant (testé)
- [ ] `server/api/shots.py:47` : ajouter `isascii()`, car `?target=²` donne une erreur 500. Refuser aussi un numéro plus grand que `NumberOfTarget` (testé)
- [ ] `server/templates/programm.html:23` : afficher `target_number + 1`, la cible 1 s'affiche « 0 » (testé)
- [ ] `server/templates/programm.html:59` et `server/static/js/update-target.js:178` : les tirs sont numérotés à l'envers par rapport à l'impression (tableau testé, SVG lu)
- [ ] `database/reader.py:210` : l'API renvoie l'id interne du tireur au lieu de `shooter_number` (testé)
- [ ] `database/competition.py:154` : le `LIMIT 100` peut empêcher d'ajouter un ancien programme. Chercher directement par id lors de l'ajout (testé)
- [ ] `server/templates/statistics.html:64` : un tireur inexistant produit `const shooter_number = None`, donc une erreur JavaScript (testé)
- [ ] `server/templates/home.html:33` : le vent est affiché en km/h alors qu'OpenWeather renvoie des m/s. Multiplier par 3,6 (lu)
- [ ] `server/templates/home.html:113` : sans programme en base, le JavaScript de l'accueil plante (lu)
- [ ] `server/templates/target_fs.html:35` : supprimer la deuxième boucle de rafraîchissement, déjà lancée par `update-target.js` (lu)
- [ ] `server/routes/default_routes.py:81` : le plein écran est bloqué à 5 cibles et ignore `NumberOfTarget` (lu)
- [ ] `server/routes/default_routes.py:60` : lire `weather.json` avec un chemin absolu, comme `server/weather.py` (lu)
- [ ] `server/routes/admin.py:111` : « Latest Groups » montre les plus anciens groupes (lu)
- [ ] `server/templates/admin/home.html:59` : remplacer `shooter.shooter_number` par `shooter.number`, le numéro est vide (lu)
- [ ] `server/static/js/statistics.js:36` : afficher le numéro quand le tireur n'a pas de nom, au lieu de « null » (lu)

## Priorité 5 – Améliorations

- [ ] Ajouter des tests pour le listener et les routes, en commençant par les cas des priorités 1 et 2
- [ ] Ajouter une CI GitHub Actions avec ruff et les tests
- [ ] Détecter le type de cible dans le `_PRCH` : tout est enregistré en `A10`, et `programm.html:75` affiche toujours cette image
- [ ] Permettre de modifier et supprimer une compétition ou une catégorie
- [ ] Héberger Chart.js et les icônes météo en local, pour un stand sans internet
- [ ] Regrouper les requêtes SQL de `/api/shots/targets/all`
- [ ] Mettre à jour `AGENTS.md:33`, qui dit qu'il n'existe aucun test

### Points encore ouverts repris de `bug_to_fix.md`

Repris de l'ancienne liste, sans nouvelle vérification complète.

- [ ] `update-target.js` : ne redessiner que si les données ont changé
- [ ] `update-target.js` : changer l'image de la cible même sans aucun tir
- [ ] Vérifier que `targetSizeM = 1.0` correspond à l'échelle des images A10 et B4
- [ ] `doc.md` : vérifier la description de la réponse de l'API et l'ordre des tirs (« 1 = most recent »)
- [ ] Ajouter un endpoint `/health` et un indicateur « dernier paquet reçu il y a X s »
- [ ] À terme : remplacer le polling par SSE ou WebSocket
