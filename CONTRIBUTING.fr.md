# Contribuer à Aetheris

English: [CONTRIBUTING.md](CONTRIBUTING.md)

Merci de votre aide. Aetheris est surtout fait de règles de revue et de contrôles : une meilleure règle est aussi utile qu'un meilleur code.

## Façons de contribuer

- Signaler un bogue ou un plantage : ouvrez un [rapport de bogue](https://github.com/adryserage/aetheris/issues/new?template=bug_report.yml).
- Signaler un faux positif : un contrôle a signalé du code correct. Utilisez le [formulaire des faux positifs](https://github.com/adryserage/aetheris/issues/new?template=false_positive.yml).
- Proposer une règle : quelque chose qu'un relecteur devrait voir et qu'Aetheris manque. Remplissez le [formulaire de nouvelle règle](https://github.com/adryserage/aetheris/issues/new?template=new_rule.yml) avant de l'écrire.
- Poser une question ou proposer une idée dans les [discussions](https://github.com/adryserage/aetheris/discussions).
- Les problèmes de sécurité passent par le [signalement privé](https://github.com/adryserage/aetheris/security/advisories/new) de GitHub, jamais par une issue publique. Voir [SECURITY.fr.md](SECURITY.fr.md).

## Discuter avant de coder

Seuls les collaborateurs peuvent ouvrir une pull request dans ce dépôt. Pour proposer un changement, ouvrez une issue ou une [discussion](https://github.com/adryserage/aetheris/discussions) qui dit ce que vous voulez changer et pourquoi. Si le mainteneur est d'accord dans ce fil, il fait le changement ou vous invite comme collaborateur pour que vous envoyiez la pull request. Sans discussion ni issue acceptée, pas d'invitation ni de pull request.

Les outils d'IA sont les bienvenus. Dites dans la pull request lesquels vous avez utilisés et pour quoi, et assurez-vous de comprendre et d'avoir exécuté chaque ligne envoyée.

## Environnement de développement

Il vous faut Python 3.13 ou plus récent, et git.

```bash
git clone https://github.com/adryserage/aetheris
cd aetheris
python -m venv .venv && source .venv/bin/activate
pip install -e ".[hosted]" pytest pytest-xdist hypothesis black isort flake8 mypy types-requests types-PyYAML
pytest tests -q -n 4
```

Lancez le serveur de votre clone dans n'importe quel client MCP avec `uvx --from /path/to/aetheris adryserage-aetheris`.

## Pull requests

1. Créez une branche depuis `main`.
2. Faites un seul changement par pull request : une règle, un correctif, un contrôle.
3. Lancez les mêmes vérifications que la CI :

   ```bash
   pip install mypy types-requests types-PyYAML -r requirements-docs.txt
   black --check --line-length 100 aetheris tests scripts
   isort --check-only --profile black aetheris tests scripts
   flake8 aetheris tests scripts --max-line-length=100 --extend-ignore=E203,W503,E501,E402,F401
   mypy aetheris
   pytest tests -q -n 4
   mkdocs build --strict
   ```

4. Ajoutez une ligne sous `[Unreleased]` dans [CHANGELOG.md](CHANGELOG.md) et [CHANGELOG.fr.md](CHANGELOG.fr.md) quand les utilisateurs verront le changement. Le contrôle Changelog échoue quand une pull request change `aetheris/` ou `pyproject.toml` sans cette ligne. Pour un changement invisible, comme une réorganisation du code ou un test, demandez au mainteneur l'étiquette `no changelog`.
5. Ouvrez la pull request vers `main` et remplissez le modèle, avec l'issue ou la discussion liée. Le mainteneur ne publie une version que quand un changement compte pour beaucoup d'utilisateurs : un changement fusionné peut donc attendre un moment sous `[Unreleased]`.

## Langue et documentation

L'anglais est la langue par défaut : code, commentaires, commits, pull requests et tous les documents. Chaque document a sa traduction française à côté, nommée `<nom>.fr.md` (`docs/tools.md` et `docs/tools.fr.md`). Changez les deux dans la même pull request : les tests comparent leur structure. `LICENSE`, `NOTICE`, `CLAUDE.md`, les playbooks et les modèles GitHub n'existent qu'en anglais. Les règles sont en anglais, le texte que reçoit votre assistant, et [`scripts/rules_fr/`](scripts/rules_fr) contient leur traduction française pour le site.

Certains fichiers sont générés. Après avoir changé une règle, un contrôle ou un playbook, lancez ceci et commitez le résultat :

```bash
python scripts/gen_rules_docs.py
python scripts/gen_diagrams.py
```

## Écrire une règle

Les règles sont dans [`aetheris/rules/`](aetheris/rules), un fichier YAML par agent. Le registre valide chaque fichier au démarrage du serveur, et les tests échouent sur une règle mal formée.

```yaml
  - id: SEC-0NN
    title: Signature or token verification skipped
    severity: critical
    check: >-
      Look for ... Report ... A ... is not a violation.
    languages: []
    references: [CWE-347, "OWASP A02:2021"]
```

- `id` : le préfixe de l'agent (`SEC`, `ARC`, `CQ`, `MET`, `DEP`, `QA`, `TYP`, `PERF`, `API`, `PRIV`) et le prochain numéro libre à trois chiffres. Ne réutilisez et ne renumérotez jamais un identifiant existant.
- `severity` : `critical` pour une faille exploitable ou une perte de données, `high` pour un bogue probable ou une faiblesse de sécurité, `medium` pour un risque de maintenance ou de performance, `low` pour une dette de style, `info` pour les métriques et les conseils.
- `check` : une à quatre phrases en anglais, à l'impératif. Dites exactement quel code chercher, et ce qui n'est *pas* une violation, pour que l'assistant ne signale pas du code sûr.
- `languages` : vide pour tous les langages, sinon des noms en minuscules comme `python` ou `typescript`.
- `references` : seulement de vrais identifiants vérifiables (CWE, OWASP, RFC, article du RGPD). Laissez la liste vide plutôt que de deviner.

Traduisez ensuite son titre et son `check` dans le fichier du même nom de [`scripts/rules_fr/`](scripts/rules_fr). `source` est l'empreinte du texte anglais : quand une règle et sa traduction ne correspondent plus, `python scripts/gen_rules_docs.py` s'arrête et donne la nouvelle valeur à écrire une fois la traduction à jour.

## Écrire un contrôle

Les contrôles sont du code déterministe dans [`aetheris/checks/`](aetheris/checks). Ils doivent :

- construire chaque résultat avec `make_finding`, et relier le nom du contrôle à sa règle dans `RULE_IDS` (`aetheris/checks/base.py`) ;
- ne lire les fichiers que par `CheckContext.read` ou `CheckContext.code` (`aetheris/checks/base.py`), qui lisent dans le dossier du projet ou, en mode hébergé, les contenus envoyés par le client. Seule exception : `aetheris/checks/registries.py`, qui lit aussi les réglages de registre de la machine ;
- ne faire aucun appel réseau, sauf ceux d'`osv_lookup` (OSV, Packagist, CISA KEV, EPSS, et VulnCheck KEV quand l'utilisateur règle un jeton), d'`unverified_package` (npm, PyPI, pypistats), de `depsdev_lookup` (deps.dev) et de `scorecard_lookup` (deps.dev, OpenSSF Scorecard) dans l'agent des dépendances, et ceux de `check_reachability` (les mêmes qu'`osv_lookup`, sans Packagist), qui passent tous par le cache (`lookup` dans `aetheris/cache.py`) ;
- ne jamais écrire sur stdout, qui transporte le protocole MCP ;
- venir avec des tests qui tournent hors ligne.

## Licence

Les versions d'avant la 4.0 étaient propriétaires, le temps de construire les bases. Aetheris a maintenant besoin de nouvelles fonctions : il est donc ouvert sous licence Apache 2.0, pour que les développeurs et tous ceux qui veulent aider puissent orienter son évolution.

En contribuant, vous acceptez que votre contribution soit sous [licence Apache 2.0](LICENSE), comme le dit la section 5 de la licence.
