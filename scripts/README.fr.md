# Scripts

English: [README.md](README.md)

Les scripts d'entretien d'Aetheris.

## extract_release_notes.py

Affiche les notes de release d'une version, tirées de `CHANGELOG.md`. Le workflow de release s'en sert pour la release GitHub.

```bash
# Notes d'une version, affichées sur stdout en UTF-8
python scripts/extract_release_notes.py 6.1.2

# Lire un autre fichier que le CHANGELOG.md du dépôt
python scripts/extract_release_notes.py 6.1.2 CHANGELOG.fr.md
```

Le script sort avec le code 1 si le changelog ou la section de la version manque. Il attend le format [Keep a Changelog](https://keepachangelog.com/), avec un titre `## [X.Y.Z] - AAAA-MM-JJ` par version.

`.github/workflows/release.yml` le lance deux fois : pour vérifier que la version a une section avant de construire quoi que ce soit, puis pour écrire la release GitHub.

## gen_rules_docs.py

Écrit les pages de référence des règles, `docs/rules/`, à partir de `aetheris/rules/*.yaml`. Relancez-le après avoir changé une règle.

```bash
python scripts/gen_rules_docs.py
```

## docs_home.py

Un hook MkDocs, lancé par `mkdocs build` et non à la main. Il donne à la page d'accueil du site les agents et les règles de `aetheris/rules/*.yaml`.

## gen_diagrams.py

Dessine deux schémas, le fonctionnement d'Aetheris et le déroulé d'une revue, dans `docs/assets/diagrams/`, en anglais et en français. Les noms des agents et les nombres de règles et de playbooks viennent du registre. Relancez-le quand ils changent.

```bash
python scripts/gen_diagrams.py
```

`README.md` et `README.fr.md` chargent les fichiers SVG depuis la branche `main` sur GitHub, ce qui marche aussi sur PyPI. Ce script ne dessine pas le schéma d'architecture, fait avec Archify.

## update_popular_packages.py

Écrit les paquets populaires auxquels `unverified_package` compare les noms, `aetheris/data/popular-npm.txt` et `popular-pypi.txt` : un nom par ligne, le plus téléchargé en premier. Lancez-le à la main avant une version, puis commitez le résultat.

```bash
python scripts/update_popular_packages.py
```

Les listes du 27 décembre 2026 viennent de :

- npm : [npm-high-impact](https://github.com/wooorm/npm-high-impact) 1.14.0 (MIT), 23 003 noms ;
- PyPI : [top-pypi-packages](https://github.com/hugovk/top-pypi-packages), écrit le 1er décembre 2026, 15 000 noms.

Quand une source ne répond pas ou donne moins de 10 000 noms, le script ne change aucun fichier.

## download_chart.py

Dessine le graphique des téléchargements PyPI par semaine, en anglais et en français (`downloads.en.svg`, `downloads.fr.svg`), à partir de pypistats.org (environ six mois de données quotidiennes, sans les miroirs). La semaine en cours est d'une couleur plus claire.

```bash
python scripts/download_chart.py stats
```

Le workflow `download-chart.yml` le lance chaque jour et publie les deux fichiers sur la branche `stats`, que `README.md` et `README.fr.md` chargent. Si pypistats ne répond pas, le script sort avec le code 1 sans rien écrire, et le dernier graphique publié reste en place.
