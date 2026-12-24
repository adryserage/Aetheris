# Aetheris

Aetheris est un serveur MCP qui donne à votre assistant de code IA des règles de revue et des contrôles sans IA. Claude Code, Cursor ou tout autre client MCP l'appelle pour relire un changement, une pull request ou un dépôt entier. C'est votre assistant qui raisonne : Aetheris n'a besoin d'aucune clé d'API et ne coûte rien à faire tourner.

## Ce qu'il apporte

- Des règles de revue : 153 règles réparties entre 10 agents (sécurité, architecture, qualité du code, métriques, dépendances, synthèse QA, typage, performance, contrats d'API, données personnelles). Chaque règle dit quoi chercher et quelle est la gravité d'un écart. Voir la [référence des règles](rules/index.md) (en anglais).
- Des contrôles déterministes : recherche de secrets, vulnérabilités connues de vos dépendances d'après la base [OSV](https://osv.dev), dépôts git cachés, métriques du code, imports circulaires et motifs de code. Les mêmes fichiers donnent toujours le même résultat. Voir [Agents](agents.md).
- Des playbooks : des méthodes de revue adaptées des [Trail of Bits Skills](https://github.com/trailofbits/skills), comme la revue différentielle d'un diff. Voir [Playbooks](playbooks.md).

Aetheris n'appelle jamais de modèle de langage. Votre assistant choisit les outils à appeler, lit votre code et écrit la revue.

## Par où commencer

1. [Installez](installation.md) le serveur dans votre client.
2. Demandez à votre assistant : « relis mes changements avec Aetheris ».
3. Lisez [le déroulé d'une revue](review-flow.md) pour voir quels outils il appelle, et dans quel ordre.

## Pages

| Page | Contenu |
| --- | --- |
| [Installation](installation.md) | `aetheris install`, configuration à la main, lancement depuis un clone |
| [Mode hébergé](hosted.md) | `aetheris serve --http` pour une instance partagée : configuration, authentification, limites |
| [Déroulé d'une revue](review-flow.md) | Les six outils dans l'ordre, avec un exemple réel |
| [Outils](tools.md) | Arguments, valeurs par défaut, résultats et limites de chaque outil |
| [Agents](agents.md) | Les 10 agents, leurs contrôles et leurs playbooks |
| [Règles](rules/index.md) | Toutes les règles, générées à partir des fichiers YAML (en anglais) |
| [Playbooks](playbooks.md) | Les 7 playbooks et leur attribution |
| [Sécurité](security.md) | Ce que le serveur lit et envoie, et comment signaler une vulnérabilité |
| [Contribuer](contributing.md) | Bogues, nouvelles règles, pull requests |
| [Publier une version](releasing.md) | Qui peut publier, et les étapes |

Aetheris est un logiciel libre sous [licence Apache 2.0](https://github.com/adryserage/aetheris/blob/main/LICENSE). Le code est sur [GitHub](https://github.com/adryserage/aetheris).
