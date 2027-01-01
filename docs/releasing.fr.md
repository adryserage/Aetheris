---
title: "Comment une version est publiée"
description: "Les étapes que suit l'administrateur du dépôt pour publier une version d'Aetheris, et ce que fait le workflow de release."
---

# Publier une version

Cette page est pour l'administrateur du dépôt, la seule personne qui peut publier. Les releases sont rares : une version ne sort que quand un changement compte pour beaucoup d'utilisateurs. D'ici là, les changements fusionnés attendent sous `[Unreleased]` dans `CHANGELOG.md`.

`main` ne change que par une pull request. Une règle GitHub l'impose : la CI et le contrôle du changelog doivent passer, la pull request est fusionnée par un commit de fusion ou en un seul commit, et `main` ne peut être ni forcée ni supprimée. Le travail se fait sur des branches courtes comme `fix/...` ou `release/X.Y.Z`, supprimées une fois fusionnées. Pousser une étiquette `vX.Y.Z` sur `main` lance le workflow de release.

## Qui fait quoi

- Les collaborateurs ouvrent des pull requests vers `main` depuis une branche. Seuls les collaborateurs peuvent en ouvrir, une fois que le mainteneur a accepté le changement dans une issue ou une discussion (voir [CONTRIBUTING.fr.md](https://github.com/adryserage/aetheris/blob/main/CONTRIBUTING.fr.md)).
- Seuls les administrateurs du dépôt peuvent publier. La règle « version tags » leur réserve la création, le déplacement et la suppression d'une étiquette `v*` : un contributeur ne peut donc pas lancer le workflow de release. L'administrateur est aussi le seul relecteur exigé par l'environnement `pypi`.
- Le dépôt est sur un compte GitHub personnel, où le propriétaire est le seul administrateur. C'est donc la seule personne qui publie.

La règle de `main` n'exige pas encore d'approbation, car le projet n'a pas d'autre relecteur que l'auteur. Quand il en aura un, passez « Required approvals » à 1 dans la règle.

## Étapes

L'exemple publie la 4.0.1. Choisissez le numéro à partir de la dernière étiquette :

- un petit changement, comme un correctif ou une amélioration mineure, augmente le dernier chiffre (4.0.0 vers 4.0.1) ;
- des nouveautés ou un correctif de sécurité augmentent le chiffre du milieu et remettent le dernier à zéro (4.0.1 vers 4.1.0) ;
- un changement majeur, comme une nouvelle version majeure d'une dépendance ou un changement qui casse des installations existantes, augmente le premier et remet les autres à zéro (4.1.0 vers 5.0.0).

1. Sur une branche `release/4.0.1` partie de `main`, préparez la version :

    - réglez `__version__ = "4.0.1"` dans `aetheris/__init__.py`, le seul endroit qui porte la version (`pyproject.toml` la lit là) ;
    - dans `CHANGELOG.md` et `CHANGELOG.fr.md`, renommez `## [Unreleased]` en `## [4.0.1] - YYYY-MM-DD` et ajoutez un `## [Unreleased]` vide au-dessus ;
    - à la fin des deux fichiers, mettez à jour les liens de comparaison :

    ```text
    [Unreleased]: https://github.com/adryserage/aetheris/compare/v4.0.1...HEAD
    [4.0.1]: https://github.com/adryserage/aetheris/compare/v4.0.0...v4.0.1
    ```

    Puis commitez et poussez :

    ```bash
    git checkout main && git pull && git checkout -b release/4.0.1
    git commit -am "release: 4.0.1" && git push -u origin release/4.0.1
    ```

2. Ouvrez une issue, puis une pull request de `release/4.0.1` vers `main` qui la ferme. Fusionnez-la une fois la CI passée :

    ```bash
    gh issue create --title "Release 4.0.1" --body "Release 4.0.1"
    gh pr create --base main --head release/4.0.1 --title "release: 4.0.1" --body "Closes #<issue>"
    gh pr checks <pr> --watch
    gh pr merge <pr> --merge
    ```

3. Vérifiez le numéro de version, puis étiquetez `main` et poussez l'étiquette. Elle lance le workflow de release, mais rien n'est public avant l'étape suivante.

    ```bash
    git checkout main && git pull && git tag v4.0.1 && git push origin v4.0.1
    ```

4. Approuvez la publication. Dans l'onglet Actions, ouvrez l'exécution « Release », cliquez sur « Review deployments », choisissez `pypi` et cliquez sur « Approve ».

## Ce que fait le workflow de release

`release.yml` vérifie d'abord que l'étiquette correspond à `__version__` dans `aetheris/__init__.py`, et que `CHANGELOG.md` a une section pour la version. Si l'une des deux vérifications échoue, il s'arrête et rien n'est publié.

Il construit ensuite le paquet et la documentation. Le paquet attend l'approbation `pypi`, puis part sur PyPI par Trusted Publishing, sans jeton. Une fois sur PyPI :

- la release GitHub est créée, avec les notes de la section de la version dans `CHANGELOG.md`, en anglais ;
- cette documentation est déployée sur GitHub Pages, en anglais et en français ;
- la version est ajoutée au [registre MCP](https://registry.modelcontextprotocol.io), à partir de `server.json`, dont le workflow remplit la version. Le registre vérifie la ligne `mcp-name` de `README.md` sur PyPI : gardez-la.

Si l'approbation est refusée ou si l'envoi vers PyPI échoue, rien de tout cela n'a lieu. Corrigez la cause et relancez (voir plus bas). PyPI répond `invalid-publisher` quand le dépôt a été renommé, même si seules les majuscules changent : ajoutez le nouveau nom dans les [réglages de publication](https://pypi.org/manage/project/adryserage-aetheris/settings/publishing/) du projet.

## Publier la documentation sans release

Un changement de documentation fusionné dans `main` arrive sur ce site à la prochaine release. Pour le publier plus tôt, lancez le workflow `Docs` depuis l'onglet Actions, ou :

```bash
gh workflow run docs.yml --ref main
```

Il construit le site depuis `main` et le déploie sur GitHub Pages. PyPI et les releases GitHub ne changent pas.

## Relancer une release

Pour relancer le workflow d'une étiquette qui existe déjà :

```bash
gh workflow run release.yml --ref v4.0.1 -f tag=v4.0.1
```

PyPI refuse une version qu'il a déjà. Quand le paquet est déjà publié, ajoutez `-f skip_pypi=true`. Ajoutez `-f skip_docs=true` pour laisser la documentation telle quelle. Le registre MCP refuse aussi une version qu'il a déjà : ce job échoue alors, sans arrêter les autres.
