# Outils

Le serveur expose six outils. Cette page les décrit en stdio. En [mode hébergé](hosted.md), `plan_review` et `run_checks` reçoivent le contenu des fichiers au lieu de chemins sur le disque. Chaque outil rend un objet JSON sous forme de texte. Un outil qui échoue rend une erreur MCP avec un message, décrit plus bas pour chacun.

| Outil | Rôle |
| --- | --- |
| [`list_agents`](#list_agents) | Lister les agents et les préréglages |
| [`plan_review`](#plan_review) | Choisir les fichiers et les agents d'une revue |
| [`get_rules`](#get_rules) | Règles et playbooks d'un agent |
| [`get_playbook`](#get_playbook) | Étapes d'un playbook, avec son attribution |
| [`run_checks`](#run_checks) | Lancer les contrôles déterministes d'un agent |
| [`synthesize_report`](#synthesize_report) | Fusionner les résultats en un seul rapport noté |

## Résultat

Les contrôles, les règles et l'assistant partagent une même forme de résultat (`Finding`). `get_rules` rend son schéma JSON.

| Champ | Type | Notes |
| --- | --- | --- |
| `agent` | identifiant d'agent | Obligatoire |
| `severity` | `critical`, `high`, `medium`, `low` ou `info` | Obligatoire |
| `message` | chaîne | Obligatoire. Les contrôles commencent par leur nom, comme `weak_crypto: ...` |
| `rule_id` | chaîne ou null | La règle concernée, comme `SEC-006` |
| `file`, `line` | chaîne, entier ou null | Emplacement, relatif à la racine du projet |
| `evidence` | chaîne ou null | La ligne en cause. Les secrets sont masqués |
| `source` | `check` ou `assistant` | `check` par défaut. Les résultats écrits par l'assistant utilisent `assistant` |

Identifiants d'agent : `security`, `architecture`, `code_quality`, `metrics`, `dependency`, `qa_synthesis`, `type_safety`, `performance`, `api_contract`, `data_privacy`.

## list_agents

Aucun argument. Rend :

- `agents` : pour chaque agent, `id`, `name`, `summary`, `rule_count`, `checks` (les noms) et `playbook_count`.
- `presets` : pour chaque préréglage, une `description` et ses `agents`.

Les préréglages sont `full`, `core`, `security-audit`, `performance-review`, `quick-scan`, `compliance-gdpr`, `compliance-hipaa`, `compliance-pci`, `type-safety`, `api-review` et `ai-generated-code`.

## plan_review

| Argument | Type | Par défaut | Notes |
| --- | --- | --- | --- |
| `scope` | `diff`, `paths` ou `repo` | `diff` | `diff` : les fichiers changés par rapport à `base` et les fichiers non suivis. `paths` : les chemins donnés. `repo` : tous les fichiers texte que laissent les exclusions ci-dessous |
| `paths` | liste de chaînes | aucun | Obligatoire et non vide quand `scope` vaut `paths`. Fichiers ou dossiers dans la racine du projet |
| `base` | chaîne | `HEAD` | Révision git du diff. Ne sert que si `scope` vaut `diff` |
| `preset` | chaîne | aucun | Nom d'un préréglage. Choisit les agents |
| `agents` | liste d'identifiants d'agent | aucun | Choisit les agents. Passe avant `preset` |
| `root` | chaîne | la racine du projet | Dossier principal d'un worktree git du projet. Les `paths` relatifs en partent, comme les `files` rendus |

Rend `root`, `scope`, `base` (null sauf si `scope` vaut `diff`), `files`, `file_count`, `lockfiles`, `truncated`, `max_files`, `languages` (nombre de fichiers par langage), `agents` et `next_steps`. Chaque entrée de `agents` a un `id`, une raison (`reason`) et les `playbooks` qui s'appliquent (chacun avec `id`, `task` et `reason`).

Les fichiers de code viennent d'abord, puis les manifestes de dépendances, puis les autres. Les fichiers de verrouillage sont donnés à part, dans `lockfiles` : seuls les contrôles de `dependency` les lisent, ajoutez-les donc aux `paths` de `run_checks` pour cet agent et pour aucun autre. Sans `agents` ni `preset`, les agents sont choisis d'après les fichiers :

- Tout fichier de code (voir [Langages](agents.md#langages)) choisit `security`, `code_quality`, `metrics`, `architecture`, `data_privacy` et `performance`.
- Un manifeste (`package.json`, `pubspec.yaml`, `requirements.txt` ou `pyproject.toml`) ou un fichier de verrouillage ajoute `dependency`.
- Des fichiers TypeScript, Python ou Java ajoutent `type_safety`.
- Un chemin qui contient `api`, `route`, `controller`, `endpoint` ou `handler` ajoute `api_contract`. Un fichier de code qui déclare des routes HTTP ou répond selon la méthode l'ajoute aussi, comme un serveur Node qui teste `req.method`.
- Sans aucune correspondance, seul `security` est lancé. `qa_synthesis` est toujours ajouté en dernier.

Limites et erreurs :

- Avec la portée `diff`, les fichiers d'un sous-module, d'un dépôt situé dans le projet ou d'un dossier lié sont laissés de côté : git signale le dossier, pas ses fichiers.
- 500 fichiers au plus (`max_files`), et autant de fichiers de verrouillage. Au-delà, `truncated` vaut `true`.
- Les fichiers de plus de 1 Mio (32 Mio pour un fichier de verrouillage), les fichiers binaires, les fichiers minifiés et ceux qu'excluent `.gitignore` ou les exclusions par défaut (comme `node_modules`, `.git`, `dist`, `build`, `vendor`) sont ignorés.
- Un chemin hors de la racine du projet est refusé. Un `root` qui n'est pas le dossier principal d'un worktree git du projet, ou d'un dépôt rangé dans le projet, l'est aussi.
- Dans un nom de fichier qui n'est pas en UTF-8 valide, les octets illisibles s'affichent « ? ».
- Un `preset` inconnu, un `scope` `paths` sans `paths`, une révision que git refuse ou un dossier qui n'est pas un dépôt git rendent une erreur.

## get_rules

| Argument | Type | Par défaut | Notes |
| --- | --- | --- | --- |
| `agent` | identifiant d'agent | obligatoire | |
| `language` | chaîne | aucun | Mis en minuscules. Garde les règles et playbooks qui nomment ce langage, et ceux qui valent pour tous |

Rend `agent`, `name`, `summary`, `language`, `rules`, `playbooks` et `finding_schema`. Une règle a `id`, `title`, `severity`, `check` (quoi chercher) et, au besoin, `languages` et `references`. Une entrée de playbook a `id`, `title`, `task`, `when`. Un agent inconnu rend une erreur.

## get_playbook

| Argument | Type | Notes |
| --- | --- | --- |
| `id` | chaîne | Un identifiant de playbook donné par `get_rules` ou `plan_review` |

Rend `id`, `task`, `agents`, `steps` et `attribution` (`title`, `author`, `source`, `license`, `license_url`, `changes`). Tout texte repris de `steps` doit garder l'attribution. Un identifiant inconnu rend une erreur qui liste ceux qui existent.

## run_checks

| Argument | Type | Par défaut | Notes |
| --- | --- | --- | --- |
| `agent` | identifiant d'agent | obligatoire | |
| `paths` | liste de chaînes | le dépôt entier | Fichiers ou dossiers dans la racine du projet |
| `root` | chaîne | la racine du projet | Dossier principal d'un worktree git du projet. Les `paths` relatifs en partent |
| `base` | chaîne | aucune | Révision git de la revue, telle que `plan_review` la donne. `unverified_package` ne vérifie alors que les paquets ajoutés depuis. Sans elle, ou pour un autre contrôle, tout est vérifié |

Rend `agent`, `checks` (les noms), `checked_files`, `findings`, `finding_count`, `errors` et `truncated`. Pour `qa_synthesis`, qui n'a aucun contrôle, il rend aussi une `note`.

- `findings` commence par les paquets malveillants et les vulnérabilités utilisées dans des attaques (DEP-013), puis est trié par gravité et limité à 200. Dans une même gravité viennent les vulnérabilités dont le score EPSS est de 10 % ou plus, puis les résultats sur tout le reste, par fichier et ligne, puis les autres vulnérabilités par score, celles qui n'en ont pas à la fin. `finding_count` donne le nombre total.
- `checked_files` compte les fichiers choisis. `hidden_git_repository` regarde aussi les dossiers hors de ce choix (voir [Agents](agents.md#ce-que-signale-chaque-controle)).
- `truncated` vaut `true` quand plus de 500 fichiers étaient concernés ou que les résultats ont été limités.
- Un contrôle qui échoue n'arrête pas les autres. Son message va dans `errors`. L'agent `dependency` y signale aussi qu'un service ne répond pas, avec ce qui manque ou l'âge des données utilisées à la place, ou qu'il y a plus de paquets qu'il n'en cherche.
- `dependency` cherche chaque paquet une seule fois dans OSV, 10 000 au plus, par requêtes de 1 000. Il lit ensuite chaque avis trouvé, 1 000 au plus par lancement et 16 à la fois, le catalogue KEV de la CISA et les scores EPSS. Chaque requête a un délai de 15 secondes, et les réponses sont gardées 24 heures en mode local. `unverified_package` cherche 200 paquets au plus par lancement, 8 à la fois, et ne garde jamais la réponse d'un paquet absent. Voir [Sécurité](security.md).
- `epss`, sur un résultat de `dependency`, est la probabilité, de 0 à 1, que la vulnérabilité soit exploitée dans les 30 prochains jours. Gardez-le en passant le résultat à `synthesize_report`.

Les contrôles de chaque agent sont listés dans [Agents](agents.md).

## synthesize_report

| Argument | Type | Notes |
| --- | --- | --- |
| `findings` | liste de résultats | Tous les résultats, des contrôles et de l'assistant |

Rend :

- `total` : résultats gardés après la fusion des doublons.
- `duplicates_removed` : résultats fusionnés avec un autre. Deux résultats sont les mêmes quand ils ont le même fichier, la même ligne et la même règle (ou, sans identifiant de règle, le même agent et le même message). Sans ligne, les résultats d'une même règle doivent aussi avoir le même message. Le plus grave est gardé.
- `score` : 100 moins 15 par résultat critical, 8 par high, 3 par medium et 1 par low, jamais sous 0. Les résultats info ne coûtent rien.
- `by_severity`, `by_agent` : les comptes.
- `top_findings` : les 20 premiers résultats, dans l'ordre de `run_checks`.

Le score résume seulement les résultats que vous donnez.
