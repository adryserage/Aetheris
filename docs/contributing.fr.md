# Contribuer

Aetheris est surtout fait de règles de revue et de contrôles : une meilleure règle aide autant qu'un meilleur code.

Le guide complet est [CONTRIBUTING.fr.md](https://github.com/adryserage/aetheris/blob/main/CONTRIBUTING.fr.md) sur GitHub. Il explique comment :

- signaler un bogue, un plantage ou un faux positif ;
- proposer une règle, par un formulaire d'issue ou une pull request ;
- préparer un environnement de développement et lancer les tests ;
- ouvrir une pull request vers la branche `main`.

Les versions d'avant la 4.0 étaient propriétaires, le temps de construire les bases. Aetheris a maintenant besoin de nouvelles fonctions : il est donc ouvert sous licence Apache 2.0, pour que les développeurs et tous ceux qui veulent aider puissent orienter son évolution et changer les choses pour les personnes qui l'utilisent.

Signalez les problèmes de sécurité en privé, comme l'explique la page [Sécurité](security.md).

Seul l'administrateur du dépôt publie les versions, comme l'explique la page [Publier une version](releasing.md).

L'anglais est la langue par défaut de la documentation, et chaque page a sa traduction française à côté, nommée `.fr.md`. Changez les deux dans la même pull request.

Les pages de règles de ce site sont générées à partir de `aetheris/rules/*.yaml`. Après avoir changé une règle, lancez `python scripts/gen_rules_docs.py` et commitez les pages de `docs/rules/` mises à jour. Les tests échouent quand elles sont périmées.
