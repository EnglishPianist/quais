# Quel quai ? — prédiction des voies à Paris Montparnasse, Gare de Lyon et Austerlitz

Toutes les 10 minutes, un workflow GitHub Actions relève les départs des trois gares
(données temps réel SNCF via l'API publique [Train Nomade](https://api.trainnomade.fr)).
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
| `build_model.py` | Recalcule `docs/model.json` (au plus une fois par heure). |
| `docs/index.html` | La page : modèle + tableau temps réel lu directement depuis l'API. |
| `tests/test_pipeline.py` | Test de bout en bout sur données simulées : `python tests/test_pipeline.py`. |

**Le modèle** : pour chaque numéro de train, la fréquence de chaque voie, avec plus de poids
pour les observations récentes (demi-vie 30 jours, pour suivre les changements de service). Quand
un train a peu d'historique, la prédiction est lissée vers la distribution des autres trains
de la même destination. Un numéro jamais vu utilise directement cette distribution. La
correspondance voie → hall est apprise automatiquement.

Les prédictions deviennent utiles après 1 à 2 semaines de collecte et fiables après environ 1 mois
sur les trains réguliers.

## Limites

- GitHub peut retarder les tâches planifiées de quelques minutes : un relevé peut parfois manquer une voie affichée très tard.
- Si Train Nomade cesse de fonctionner, la source d'origine est le flux SIRI Lite de la SNCF
  ([transport.data.gouv.fr](https://transport.data.gouv.fr/datasets/horaires-sncf)) : seule la fonction `fetch` de `collect.py` serait à adapter.
- C'est une estimation : vérifiez toujours l'affichage en gare.
