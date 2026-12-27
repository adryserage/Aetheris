# Aetheris

Des règles de revue de code et des vérifications reproductibles pour votre assistant de code IA, servies par MCP. C'est votre assistant qui raisonne : Aetheris n'a besoin d'aucune clé d'API et ne coûte rien à faire tourner.

[![PyPI](https://img.shields.io/pypi/v/adryserage-aetheris)](https://pypi.org/project/adryserage-aetheris/) [![Téléchargements](https://static.pepy.tech/badge/adryserage-aetheris)](https://pepy.tech/projects/adryserage-aetheris) [![Téléchargements par mois](https://img.shields.io/pypi/dm/adryserage-aetheris)](https://pypistats.org/packages/adryserage-aetheris)

[English](https://github.com/adryserage/aetheris/blob/main/README.md)

## Ce qu'il fait

Demandez à Claude Code, à Cursor ou à n'importe quel client MCP de relire un changement : il peut appeler Aetheris pour deux types d'aide.

- Les règles de revue de 10 agents : sécurité, architecture, qualité du code, métriques, dépendances, typage, performance, contrats d'API, données personnelles, et synthèse QA, qui réunit les résultats des autres en un seul rapport. Chaque règle dit quoi chercher et quelle est sa gravité.
- Des vérifications sans IA : recherche de secrets, vulnérabilités connues de vos dépendances (base [OSV](https://osv.dev)), dépendances directes au score [OpenSSF Scorecard](https://scorecard.dev) bas, métriques des fichiers, code dupliqué et imports circulaires. Elles repèrent aussi les routes d'API que rien n'appelle, les appels vers des routes inexistantes, et des motifs de code pour la sécurité, le typage, la performance et les données personnelles. Elles rendent le même résultat à chaque fois.

Votre assistant choisit les outils à appeler, lit votre code et écrit la revue. Aetheris n'appelle jamais de modèle de langage.

![L'assistant appelle Aetheris par MCP ; Aetheris lit le projet, et n'appelle le réseau que pour se renseigner sur vos dépendances](https://raw.githubusercontent.com/adryserage/aetheris/main/docs/assets/diagrams/how-it-works.fr.svg)

Le [site](https://adryserage.github.io/Aetheris/fr/) déroule une vraie revue et contient toute la documentation. La [page Architecture](https://adryserage.github.io/Aetheris/fr/architecture/) montre comment le paquet est construit.

## Installation

Aetheris tourne en local avec [`uvx`](https://docs.astral.sh/uv/). Il n'y a aucun compte à créer.

La méthode la plus rapide l'ajoute à chaque client trouvé (Claude Code, Cursor, Claude Desktop) :

```bash
uvx --from adryserage-aetheris aetheris install
```

Ajoutez `--client cursor` pour viser un seul client, ou `--project` pour écrire la configuration du projet courant. `aetheris uninstall` le retire. Pour le configurer à la main :

### Claude Code

```bash
claude mcp add aetheris -- uvx adryserage-aetheris
```

### Cursor

Ajoutez ceci à `.cursor/mcp.json` dans votre projet, ou à `~/.cursor/mcp.json` :

```json
{
  "mcpServers": {
    "aetheris": {
      "command": "uvx",
      "args": ["adryserage-aetheris"]
    }
  }
}
```

### Autres clients MCP

Lancez `uvx adryserage-aetheris` comme serveur stdio.

### Instance partagée en HTTP

`aetheris serve --http` sert les mêmes outils en MCP streamable HTTP, avec une authentification par jeton ou par OAuth. L'assistant envoie le contenu des fichiers et le serveur ne lit aucun disque. Installez-le avec `pip install "adryserage-aetheris[hosted]"` ou construisez le `Dockerfile`. La configuration et les limites sont dans le [guide du mode hébergé](https://adryserage.github.io/Aetheris/fr/hosted/).

Demandez ensuite à votre assistant, par exemple, « relis mes changements indexés avec Aetheris » ou « fais un audit de sécurité Aetheris de ce dépôt ».

## Outils

Aetheris expose six outils. Ensemble, ils forment le déroulé de revue que suit votre assistant.

![Déroulé d'une revue : plan_review, puis get_rules, get_playbook et run_checks pour chaque agent, puis synthesize_report](https://raw.githubusercontent.com/adryserage/aetheris/main/docs/assets/diagrams/review-flow.fr.svg)

| Outil | Ce qu'il rend |
|-------|---------------|
| `list_agents` | Les 10 agents (sécurité, architecture, qualité du code, métriques, dépendances, synthèse QA, typage, performance, contrat d'API, données personnelles) et les ensembles prédéfinis, comme un audit de sécurité |
| `plan_review` | Les fichiers à relire par ordre de priorité (votre diff git, des chemins donnés ou tout le dépôt), les langages trouvés, et les agents à lancer, chacun avec sa raison |
| `get_rules` | Les règles de revue d'un agent, au besoin pour un langage, et le schéma d'un résultat |
| `run_checks` | Les résultats des vérifications d'un agent : secrets, dépôts git cachés, vulnérabilités connues (OSV, classées avec CISA KEV et EPSS), dépendances directes au score OpenSSF Scorecard bas, métriques, imports circulaires, et motifs de sécurité, de typage, de performance, d'API ou de données personnelles |
| `get_playbook` | Une méthode de revue à suivre, comme la revue différentielle d'un diff ou la vérification des faux positifs, adaptée des [Trail of Bits Skills](https://github.com/trailofbits/skills). `plan_review` et `get_rules` disent lesquelles s'appliquent |
| `synthesize_report` | Un rapport unique à partir de tous les résultats : doublons fusionnés, tri par gravité, comptes et score de 0 à 100 |

Les 10 agents portent 155 règles, rangées en fichiers YAML dans [`aetheris/rules/`](https://github.com/adryserage/aetheris/tree/main/aetheris/rules).

## Ce qui quitte votre machine

En mode local, Aetheris lit les fichiers de votre dossier de projet (ou d'un de ses worktrees git) et n'envoie rien à aucun fournisseur d'IA. Les seuls appels réseau sont ceux de deux vérifications de l'agent des dépendances (`run_checks` avec `agent="dependency"`). `osv_lookup` envoie des noms de paquets et des versions à l'API d'OSV, des identifiants CVE à l'API EPSS, et télécharge le catalogue KEV de la CISA. `scorecard_lookup` envoie les noms et les versions des dépendances directes npm et PyPI à l'API deps.dev, et le nom `owner/repo` des dépôts GitHub qu'elles déclarent à l'API d'OpenSSF Scorecard. Les réponses sont gardées 24 heures sur votre machine : voir [Sécurité](https://adryserage.github.io/Aetheris/fr/security/). Le fournisseur de votre assistant voit toujours ce que votre assistant lit, comme sans Aetheris.

## Contribuer

Les bogues vont dans les [GitHub Issues](https://github.com/adryserage/aetheris/issues), les questions et les idées dans les [discussions](https://github.com/adryserage/aetheris/discussions). Seuls les collaborateurs peuvent ouvrir une pull request : commencez par une issue ou une discussion. [CONTRIBUTING.fr.md](https://github.com/adryserage/aetheris/blob/main/CONTRIBUTING.fr.md) explique pourquoi et comment. Une amélioration des règles de revue compte autant qu'une amélioration du code.

## Versions

Un petit changement augmente le dernier chiffre de la version (4.0.1), un correctif de sécurité celui du milieu (4.1.0) et un changement majeur le premier (5.0.0), en remettant à zéro ceux qui suivent. Une release ne contient que des changements importants : passez toujours à la dernière version, même quand le premier chiffre ou celui du milieu change. Chaque changement est listé dans [CHANGELOG.fr.md](https://github.com/adryserage/aetheris/blob/main/CHANGELOG.fr.md), et chaque version a son étiquette et sa [release GitHub](https://github.com/adryserage/aetheris/releases).

Les releases sont rares : le mainteneur en publie une quand un changement compte pour beaucoup d'utilisateurs. D'ici là, les changements fusionnés attendent sous `[Unreleased]`. Pour lancer la branche `main` actuelle au lieu de la dernière release :

```bash
uvx --from git+https://github.com/adryserage/Aetheris adryserage-aetheris
```

## Licence

Licence Apache 2.0. Voir [LICENSE](https://github.com/adryserage/aetheris/blob/main/LICENSE) et [NOTICE](https://github.com/adryserage/aetheris/blob/main/NOTICE).

Les playbooks de [`aetheris/playbooks/trailofbits/`](https://github.com/adryserage/aetheris/tree/main/aetheris/playbooks/trailofbits) sont adaptés des [Trail of Bits Skills](https://github.com/trailofbits/skills) et restent sous [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.fr). Chaque fichier nomme son auteur, sa source et ce qui a été modifié.

Les données d'[OpenSSF Scorecard](https://scorecard.dev) sont sous [CDLA Permissive 2.0](https://cdla.dev/permissive-2-0/), celles de [deps.dev](https://deps.dev) sous [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr).

## Téléchargements

[![Téléchargements PyPI par semaine](https://raw.githubusercontent.com/adryserage/aetheris/stats/downloads.fr.svg)](https://pepy.tech/projects/adryserage-aetheris)

Le graphique est redessiné chaque jour à partir de [pypistats.org](https://pypistats.org/packages/adryserage-aetheris), qui garde environ six mois d'historique. [pepy.tech](https://pepy.tech/projects/adryserage-aetheris) donne les totaux depuis la première version.
