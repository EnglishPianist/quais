# Quel quai ? — prédiction des voies à Paris Montparnasse, Gare de Lyon et Austerlitz

Toutes les 10 minutes, un workflow GitHub Actions relève les départs des trois gares, à partir
de deux sources temps réel : l'API publique [Train Nomade](https://api.trainnomade.fr) et, en
secours, le flux SNCF SIRI Lite Estimated Timetable ([transport.data.gouv.fr](https://transport.data.gouv.fr/datasets/horaires-sncf)),
sur lequel Train Nomade s'appuie lui-même. Chaque nuit, un second workflow lit les horaires
théoriques GTFS de la SNCF pour les 14 jours à venir (TGV, Intercités, TER ; pas de Transilien).
Il enregistre, pour chaque train, le hall puis la voie finale affichés. Une page web
(GitHub Pages) montre les prochains départs avec :

- **en vert**, la voie déjà affichée par la SNCF ;
- **en vert foncé**, le hall affiché, avec la voie la plus probable dans ce hall ;
- **en pointillés jaunes**, la voie prédite d'après l'historique, avec sa probabilité.

Touchez un train pour voir le détail : probabilités par hall et par voie, derniers relevés,
délai habituel d'affichage.

## Mise en route

1. Créer un dépôt **public** sur GitHub (Pages est gratuit pour les dépôts publics) et y pousser ces fichiers.
2. **Settings → Actions → General → Workflow permissions** : cocher *Read and write permissions*.
3. **Settings → Pages** : Source *Deploy from a branch*, branche `main`, dossier `/docs`.
4. **Actions → Collecte des voies → Run workflow** pour un premier relevé.
5. Ouvrir `https://<utilisateur>.github.io/<depot>/` sur le téléphone puis « Ajouter à l'écran d'accueil ».

## Fonctionnement

| Fichier | Rôle |
|---|---|
| `collect.py` | Un relevé de l'API ; met à jour `data/days/AAAA-MM-JJ.json` (une entrée par départ : n°, heure, destination, hall, voie, heure d'affichage, changements de voie). |
| `build_schedule.py` | Chaque nuit : `docs/horaires.json`, départs prévus sur 14 jours (GTFS SNCF). |
| `build_model.py` | Recalcule `docs/model.json` (au plus une fois par heure). |
| `docs/index.html` | La page : modèle + tableau temps réel lu directement depuis l'API. |
| `tests/` | Tests sur données simulées : `python tests/test_pipeline.py` et `python tests/test_sources.py`. |

**Le modèle** (validation glissante : chaque jour est prédit avec les jours précédents) :
- jour de la semaine pris en compte à Montparnasse et Austerlitz (aucun effet mesuré à Gare de Lyon) ;
- sur la page, les voies déjà prises par un autre départ à ± 25 min sont écartées (sauf trains couplés) ;
- rotations : quand la rame d'un départ arrive d'abord sur une voie connue, cette voie est proposée ;
- les pourcentages affichés sont recalés sur les taux de réussite réellement mesurés.

Base : pour chaque numéro de train, la fréquence de chaque voie, avec plus de poids
pour les observations récentes (demi-vie 30 jours, pour suivre les changements de service). Quand
un train a peu d'historique, la prédiction est lissée vers la distribution des autres trains
de la même destination. Un numéro jamais vu utilise directement cette distribution. La
correspondance voie → hall est apprise automatiquement.

Les prédictions deviennent utiles après 1 à 2 semaines de collecte et fiables après environ 1 mois
sur les trains réguliers.

## Limites

- GitHub peut retarder les tâches planifiées de quelques minutes : un relevé peut parfois manquer une voie affichée très tard.
- Si Train Nomade cesse de fonctionner, la collecte continue avec le seul flux SIRI Lite (fenêtre plus courte : 60 min).
- Le sélecteur de date de la page montre les départs prévus d'un autre jour, avec la voie prédite.
- C'est une estimation : vérifiez toujours l'affichage en gare.
