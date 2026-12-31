---
title: "Installer le serveur MCP dans Claude Code ou Cursor"
description: "Ajoutez Aetheris à Claude Code, Cursor ou Claude Desktop avec une commande, ou à la main. Il ne demande ni compte ni clé d'API."
---

# Installation

Aetheris tourne en local avec [`uvx`](https://docs.astral.sh/uv/), fourni avec uv. Il n'y a aucun compte à créer ni aucune clé d'API à régler. Le paquet demande Python 3.13 ou plus récent, que `uvx` télécharge si votre machine ne l'a pas.

## Installation automatique

```bash
uvx --from adryserage-aetheris aetheris install
```

La commande ajoute le serveur à chaque client pris en charge qu'elle trouve : Claude Code, Cursor et Claude Desktop. Redémarrez ensuite le client, puis demandez-lui : « relis mes changements avec Aetheris ».

| Option | Effet |
| --- | --- |
| `--client <id>` | Installe dans un seul client : `claude-code`, `cursor` ou `claude-desktop`. La valeur par défaut est `all`, soit tous les clients trouvés sur la machine. |
| `--project` | Écrit la configuration du dossier courant au lieu de votre configuration personnelle. Claude Code utilise sa portée projet et Cursor `.cursor/mcp.json`. Claude Desktop n'a pas de fichier par projet : il est ignoré. |

Retirez le serveur avec les mêmes options :

```bash
uvx --from adryserage-aetheris aetheris uninstall
```

Ce que reçoit chaque client :

- Claude Code : l'installateur lance `claude mcp add` (portée `user`, ou `project` avec `--project`). Si la commande `claude` n'est pas dans votre chemin, il affiche la commande à lancer vous-même.
- Cursor : une entrée `aetheris` dans `~/.cursor/mcp.json`, ou dans `.cursor/mcp.json` avec `--project`.
- Claude Desktop : une entrée `aetheris` dans `claude_desktop_config.json` (`~/Library/Application Support/Claude/` sur macOS, `%APPDATA%\Claude\` sur Windows, `~/.config/Claude/` sur Linux).

L'installateur ajoute ou retire seulement l'entrée `aetheris`. Il laisse le reste du fichier tel quel et ne réécrit jamais un fichier qu'il ne peut pas lire comme du JSON. Il enregistre le chemin absolu de `uvx` quand il le trouve, car les applications de bureau démarrent souvent sans le chemin de votre terminal.

## Installation à la main

### Claude Code

```bash
claude mcp add aetheris -- uvx adryserage-aetheris
```

Ajoutez `--scope project` pour partager le serveur avec le projet, ou `--scope user` pour l'avoir dans tous vos projets.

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

Lancez `uvx adryserage-aetheris` comme serveur stdio. Quand le paquet est installé, `aetheris serve` et `python -m aetheris` lancent le même serveur.

Pour une instance partagée en HTTP, voir [Mode hébergé](hosted.md).

## Choisir le dossier du projet

Le serveur lit les fichiers d'un seul dossier, la racine du projet. Par défaut, c'est le dossier où le client le lance. Réglez `AETHERIS_ROOT` pour en choisir un autre. Chaque chemin que l'assistant passe à un outil est cherché dans cette racine, et un chemin qui en sort est refusé. Pour relire un worktree git du projet rangé ailleurs, l'assistant passe son dossier principal dans `root`.

Dans un client configuré en JSON, ajoutez une table `env` à l'entrée :

```json
{
  "mcpServers": {
    "aetheris": {
      "command": "uvx",
      "args": ["adryserage-aetheris"],
      "env": { "AETHERIS_ROOT": "/path/to/project" }
    }
  }
}
```

## Ajouter VulnCheck KEV (facultatif)

Aetheris n'a besoin d'aucune clé. Si vous avez un compte [VulnCheck](https://www.vulncheck.com), qui est gratuit, son jeton ajoute [VulnCheck KEV](https://www.vulncheck.com/kev) au catalogue de la CISA : voir [ce qu'il apporte](agents.md#vulncheck-kev-facultatif). Réglez `VULNCHECK_API_TOKEN` dans la table `env` de votre client :

```json
{
  "mcpServers": {
    "aetheris": {
      "command": "uvx",
      "args": ["adryserage-aetheris"],
      "env": { "VULNCHECK_API_TOKEN": "votre-jeton" }
    }
  }
}
```

Ne mettez pas le jeton dans un fichier de configuration que vous commitez. Aetheris l'envoie seulement à `api.vulncheck.com`, et ne l'écrit jamais dans un résultat, une erreur, un journal ou le cache.

Le catalogue est téléchargé en entier, environ 7 Mo : VulnCheck n'apprend donc rien de votre projet. Sa lecture prend environ 2 secondes et jusqu'à 500 Mo de mémoire, une fois par 24 heures, ou à chaque lancement si vous avez coupé le cache. Le [mode hébergé](hosted.md) ignore le jeton.

## Mettre à jour, et lancer une version pas encore publiée

`uvx` garde la première version téléchargée. Pour passer à la dernière version publiée, lancez ceci une fois, puis redémarrez votre client :

```bash
uvx adryserage-aetheris@latest </dev/null
```

Cette documentation suit la branche `main`, qui peut être en avance sur la dernière version publiée. Ce qui est fusionné sans être publié figure sous `[Unreleased]` dans le [journal des changements](https://github.com/adryserage/aetheris/blob/main/CHANGELOG.fr.md). Pour l'utiliser dès maintenant, faites lancer `main` à votre client :

```bash
claude mcp add aetheris -- uvx --from git+https://github.com/adryserage/aetheris adryserage-aetheris
```

## Lancer un clone local

Pour essayer un clone du dépôt, donnez son dossier à `uvx` avec `--from` :

```bash
uvx --from /path/to/aetheris aetheris install
```

L'entrée que `install` enregistre nomme toujours le paquet publié. Pour qu'un client lance votre clone, configurez-le à la main avec la commande `uvx --from /path/to/aetheris adryserage-aetheris` :

```bash
claude mcp add aetheris -- uvx --from /path/to/aetheris adryserage-aetheris
```

## Vérifier que tout marche

Demandez à votre assistant la liste des outils d'Aetheris, ou lancez `aetheris --version` dans un terminal. Le serveur expose sept outils, décrits dans [Outils](tools.md).

## Problèmes courants

| Ce que vous voyez | Quoi faire |
| --- | --- |
| Le client n'affiche pas Aetheris | Redémarrez-le : les clients lisent leur configuration au démarrage. Une application de bureau peut ne pas trouver `uvx` ; `aetheris install` enregistre son chemin absolu. |
| `No supported client found` | Aucun client n'a été trouvé. Nommez-le avec `--client`, ou ajoutez `uvx adryserage-aetheris` à la main comme serveur stdio. |
| `plan_review` répond que git a échoué | La racine du projet n'est pas un dépôt git. Demandez une revue de tout le dossier ou de chemins précis, ou réglez `AETHERIS_ROOT`. |
| Un chemin est refusé | Il est hors de la racine du projet. Voir [Choisir le dossier du projet](#choisir-le-dossier-du-projet). |
| `osv_lookup`, `depsdev_lookup` ou `scorecard_lookup` signale une erreur | OSV, Packagist, la CISA, FIRST, deps.dev ou OpenSSF Scorecard n'a pas répondu. Le message dit ce qui manque, ou l'âge des données utilisées. Les autres contrôles ont bien tourné ; relancez l'agent `dependency` plus tard. |
| `unverified_package` signale une erreur | npm, PyPI ou un compteur de téléchargements n'a pas répondu (relancez l'agent `dependency` plus tard), ou des paquets peuvent venir d'un registre privé et n'ont pas été cherchés, ce qui est normal. |
| `VulnCheck KEV catalog unreadable` | Avec `HTTPError`, VulnCheck a sans doute refusé le jeton : vérifiez `VULNCHECK_API_TOKEN`, ou retirez-le pour couper l'option. Les autres sources ont bien répondu. |
