# Architecture

Aetheris a deux points d'entrée, qui servent les sept mêmes outils. En mode local, le serveur stdio lit votre projet sur le disque. En mode hébergé, une application HTTP vérifie un jeton Bearer, et votre assistant envoie le contenu des fichiers à chaque appel. Aucun des deux modes n'appelle de modèle de langage.

![Architecture d'Aetheris : le serveur stdio et l'application HTTP hébergée servent les outils MCP, qui utilisent le registre, la sélection des fichiers, les contrôles déterministes et la synthèse](assets/diagrams/architecture.fr.svg)

[Ouvrir le schéma interactif](assets/diagrams/architecture.html) (en anglais). Sélectionnez une boîte pour voir son rôle et les lignes de code d'où elle vient.

## Composants

- `cli.py` : `aetheris install` et `uninstall` ajoutent ou retirent l'entrée MCP dans Claude Code, Cursor ou Claude Desktop. `aetheris serve` lance le serveur stdio, et `aetheris serve --http` l'application hébergée.
- `server.py` : les sept outils (`list_agents`, `plan_review`, `get_rules`, `get_playbook`, `run_checks`, `check_reachability`, `synthesize_report`) et les instructions envoyées au client à la connexion.
- `hosted.py` : l'application Starlette du mode hébergé. Elle limite la taille des requêtes et les hôtes acceptés, puis exige un jeton. Voir [Mode hébergé](hosted.md).
- `registry.py` : charge les règles des 10 agents et les playbooks au chargement du paquet.
- `files.py` et `changes.py` : choisissent les fichiers à relire en mode local (diff git, chemins ou dépôt entier), et refusent un chemin hors du projet.
- `checks/` : les 15 contrôles sans IA. Deux seulement utilisent le réseau : `osv_lookup` (OSV pour les vulnérabilités, puis le catalogue KEV de la CISA et les scores EPSS pour les classer, dans `vulnerabilities.py`) et `unverified_package` (npm, PyPI et pypistats.org, dans `packages.py`). `registries.py` trouve les registres privés, dont les paquets n'y sont jamais cherchés.
- `data/` : les paquets populaires de npm et de PyPI, écrits par `scripts/update_popular_packages.py`.
- `reachability.py` : pour `check_reachability`, interroge les mêmes services sur un seul paquet, puis trouve ses imports et dit si c'est une dépendance directe.
- `cache.py` : garde 24 heures les réponses de ces services dans le dossier de cache de l'utilisateur. Le mode hébergé ne garde que les données publiques, en mémoire.
- `synthesis.py` : fusionne les résultats en double et calcule le score de 0 à 100.
