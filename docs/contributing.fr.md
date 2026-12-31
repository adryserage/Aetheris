---
title: "Proposer une règle, un contrôle ou une correction"
description: "Comment signaler un bogue ou un faux positif dans Aetheris, proposer une règle de revue, lancer les tests et modifier ce site."
---

# Contribuer

Aetheris est surtout fait de règles de revue et de contrôles : une meilleure règle aide autant qu'un meilleur code.

Le guide complet est [CONTRIBUTING.fr.md](https://github.com/adryserage/aetheris/blob/main/CONTRIBUTING.fr.md) sur GitHub. Il explique comment :

- signaler un bogue, un plantage ou un faux positif ;
- proposer une règle, par un formulaire d'issue ;
- préparer un environnement de développement et lancer les tests ;
- ouvrir une pull request vers la branche `main`, ce que seuls les collaborateurs peuvent faire, une fois le changement accepté dans une issue ou une discussion.

Les versions d'avant la 4.0 étaient propriétaires, le temps de construire les bases. Aetheris a maintenant besoin de nouvelles fonctions : il est donc ouvert sous licence Apache 2.0, pour que les développeurs et tous ceux qui veulent aider puissent orienter son évolution.

Signalez les problèmes de sécurité en privé, comme l'explique la page [Sécurité](security.md).

Seul l'administrateur du dépôt publie les versions, comme l'explique la page [Publier une version](releasing.md).

L'anglais est la langue par défaut de la documentation, et chaque page a sa traduction française à côté, nommée `.fr.md`. Changez les deux dans la même pull request.

Les pages de règles de ce site sont générées à partir de `aetheris/rules/*.yaml`. Après avoir changé une règle, traduisez-la dans `scripts/rules_fr/`, lancez `python scripts/gen_rules_docs.py` et commitez les pages de `docs/rules/` mises à jour. Les tests échouent quand elles sont périmées.

Les textes de la page d'accueil sont en tête de `docs/index.md` et de `docs/index.fr.md`, et sa mise en page dans `overrides/home.html`. Ses agents et ses règles sont lus dans les fichiers YAML à chaque construction. Pour voir le site pendant que vous le modifiez :

```bash
pip install -r requirements-docs.txt
mkdocs serve
```
