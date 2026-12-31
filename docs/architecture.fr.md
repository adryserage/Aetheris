---
title: "Comment le serveur MCP est construit"
description: "Les deux points d'entrée d'Aetheris, stdio en local et HTTP en mode hébergé, et ce qu'ils partagent, avec un schéma interactif."
---

# Architecture

Aetheris a deux points d'entrée, qui servent les sept mêmes outils. En mode local, le serveur stdio lit votre projet sur le disque. En mode hébergé, une application HTTP vérifie un jeton Bearer, et votre assistant envoie le contenu des fichiers à chaque appel. Aucun des deux modes n'appelle de modèle de langage.

![Architecture d'Aetheris : le serveur stdio et l'application HTTP hébergée servent les outils MCP, qui utilisent le registre, la sélection des fichiers, les contrôles déterministes et la synthèse, et aetheris check lance les mêmes contrôles sans assistant](assets/diagrams/architecture.fr.svg)

[Ouvrir le schéma interactif](assets/diagrams/architecture.html) (en anglais). Sélectionnez une boîte pour voir son rôle et les lignes de code d'où elle vient.

## Composants

- `cli.py` : `aetheris install` et `uninstall` ajoutent ou retirent l'entrée MCP dans Claude Code, Cursor ou Claude Desktop. `aetheris serve` lance le serveur stdio, et `aetheris serve --http` l'application hébergée. `aetheris check` lance les contrôles sans assistant.
- `server.py` : les sept outils (`list_agents`, `plan_review`, `get_rules`, `get_playbook`, `run_checks`, `check_reachability`, `synthesize_report`) et les instructions envoyées au client à la connexion.
- `hosted.py` : l'application Starlette du mode hébergé. Elle limite la taille des requêtes et les hôtes acceptés, puis exige un jeton. Voir [Mode hébergé](hosted.md).
- `registry.py` : charge les règles des 10 agents et les playbooks au chargement du paquet.
- `files.py` et `changes.py` : choisissent les fichiers à relire en mode local (diff git, chemins ou dépôt entier), et refusent un chemin hors du projet.
- `checks/` : les 17 contrôles sans IA. Quatre seulement utilisent le réseau. `osv_lookup` demande les vulnérabilités à OSV, et à Packagist pour les paquets PHP (`packagist.py`), puis les classe avec le catalogue KEV de la CISA, le catalogue facultatif VulnCheck KEV et les scores EPSS (`vulnerabilities.py`). `unverified_package` interroge npm, PyPI et pypistats.org sur les paquets peu connus (`packages.py`), et `registries.py` trouve les registres privés, dont les paquets n'y sont jamais cherchés. `depsdev_lookup` demande à deps.dev les paquets dépréciés et les licences (`depsdev.py`), qu'il compare à la politique d'`aetheris.toml`, et `development.py` trouve les paquets qui ne servent qu'au développement. `scorecard_lookup` demande à deps.dev le dépôt de chaque dépendance directe, puis son score à OpenSSF Scorecard (`scorecard.py`), et `workspaces.py` trouve les paquets qui appartiennent au projet. Avec `base`, ces quatre contrôles ne cherchent que les paquets ajoutés ou changés depuis cette révision git.
- `data/` : les paquets populaires de npm et de PyPI, écrits par `scripts/update_popular_packages.py`.
- `reachability.py` : pour `check_reachability`, interroge les services d'`osv_lookup` sur un seul paquet, puis trouve ses imports et dit si c'est une dépendance directe.
- `cache.py` : garde 24 heures les réponses de ces services dans le dossier de cache de l'utilisateur. Le mode hébergé ne garde que les données publiques, en mémoire.
- `report.py` : `aetheris check`, qui écrit les résultats des contrôles en texte ou en SARIF. Voir [Contrôles en CI](ci.md).
- `synthesis.py` : fusionne les résultats en double et calcule le score de 0 à 100.
