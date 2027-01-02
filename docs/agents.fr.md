---
title: "Agents de revue de code et leurs contrôles"
description: "Les agents d'Aetheris, de la sécurité aux données personnelles : leurs règles, ce que signale chaque contrôle, les préréglages et les langages reconnus."
---

# Agents

Un agent est un groupe de règles de revue, avec les contrôles déterministes qui vont avec. Il y en a 10. `get_rules` rend les règles d'un agent, `run_checks` lance ses contrôles, et `plan_review` choisit les agents à lancer. Le texte complet des règles est dans la [référence des règles](rules/index.md).

Un contrôle parcourt du texte et rend des résultats avec l'identifiant de la règle concernée. Les contrôles sont des heuristiques : votre assistant confirme chaque résultat en lisant le code. Une règle sans contrôle, et un agent sans contrôle, sont relus par l'assistant qui lit les fichiers.

| Agent | Règles | Contrôles | Playbooks |
| --- | --- | --- | --- |
| [`security`](rules/security.md) | 29 | `secret_scan`, `security_patterns`, `hidden_git_repository` | 6 |
| [`architecture`](rules/architecture.md) | 14 | `circular_imports` | 0 |
| [`code_quality`](rules/code_quality.md) | 17 | `metric_thresholds`, `duplicate_blocks` | 0 |
| [`metrics`](rules/metrics.md) | 9 | `file_metrics` | 0 |
| [`dependency`](rules/dependency.md) | 16 | `manifest_parse`, `osv_lookup`, `unverified_package`, `depsdev_lookup`, `scorecard_lookup` | 1 |
| [`qa_synthesis`](rules/qa_synthesis.md) | 14 | aucun | 2 |
| [`type_safety`](rules/type_safety.md) | 14 | `type_patterns` | 0 |
| [`performance`](rules/performance.md) | 14 | `performance_patterns` | 0 |
| [`api_contract`](rules/api_contract.md) | 15 | `api_patterns`, `orphan_endpoints` | 1 |
| [`data_privacy`](rules/data_privacy.md) | 15 | `pii_patterns` | 1 |

## Ce que signale chaque contrôle

Le message de chaque résultat commence par un nom. Quand une règle est indiquée, le résultat porte son identifiant.

| Agent et contrôle | Noms des résultats (règle) |
| --- | --- |
| `security` / `secret_scan` | Clés et jetons de fournisseurs, en-têtes de clé privée et secrets semblables (SEC-005). Les valeurs sont masquées. Les correspondances sûres sont `critical`, les autres `medium`, dans tous les fichiers, tests et doc compris. Les valeurs d'exemple documentées, comme les clés AWS qui finissent par `EXAMPLE`, ne sont pas signalées, ni les références comme `token: body.token` en JavaScript et TypeScript, ni un mot de passe qui n'est que `${VAR}` dans une chaîne de connexion, ni un en-tête de clé privée seul dans sa chaîne |
| `security` / `security_patterns` | `sql_injection` (SEC-001, pas signalé pour une f-string Python qui n'insère que des constantes de module, ni pour un gabarit JavaScript ou TypeScript étiqueté `sql`, qui envoie ses valeurs en paramètres, sauf s'il en insère une avec `sql.raw` ou `sql.unsafe`), `xss` (SEC-003, JavaScript et TypeScript seulement), `command_injection` (SEC-002, Python, JavaScript et TypeScript : une commande shell construite avec des variables ; pas une commande constante, ni une liste d'arguments sans shell, ni une valeur passée à `shlex.quote`), `dynamic_eval` (SEC-004 : `eval`, et aussi `exec` en Python et `new Function` en JavaScript quand le code n'est pas une constante), `weak_crypto` (SEC-006, pas pour un identifiant court comme `substr(sha1($id), 0, 8)`), `insecure_random` (SEC-008) |
| `security` / `hidden_git_repository` | Un dossier qui ne s'appelle pas `.git` mais qui en a la forme (SEC-029). git lancé dedans obéit à sa configuration. `critical` quand il a un hook actif ou un réglage qui n'est pas connu comme sans danger, `medium` sinon. Regarde tous les dossiers du projet, même ceux que `.gitignore` exclut, quel que soit `paths`, et ne lance jamais git. En mode hébergé, il ne voit que les fichiers envoyés |
| `architecture` / `circular_imports` | `circular_imports` (ARC-001) pour Python, JavaScript et TypeScript |
| `code_quality` / `metric_thresholds` | `complexity` (CQ-004, au-dessus de 15), `nesting` (CQ-005, au-dessus de 4), `function_length` (CQ-006, au-dessus de 80 lignes) |
| `code_quality` / `duplicate_blocks` | `duplicate_block` (CQ-007), blocs de 5 lignes ou plus répétés dans un même fichier |
| `metrics` / `file_metrics` | `file_metrics` : taille et complexité de chaque fichier, gravité `info`, sans identifiant de règle |
| `dependency` / `manifest_parse` | `manifest_parse` (DEP-011) : un manifeste ou un fichier de verrouillage illisible |
| `dependency` / `osv_lookup` | `osv_lookup` (DEP-001) : un paquet installé ou épinglé qui a des vulnérabilités connues dans [OSV](https://osv.dev), et dans [Packagist](https://packagist.org) pour PHP. `known_exploited` (DEP-013, `critical`) : le même, quand l'une d'elles est dans le [catalogue KEV de la CISA](https://www.cisa.gov/known-exploited-vulnerabilities-catalog), celui des vulnérabilités utilisées dans des attaques, ou dans [VulnCheck KEV](https://www.vulncheck.com/kev) si vous [réglez un jeton](#vulncheck-kev-facultatif). `malicious_package` (DEP-013, `critical`) : un paquet qu'OSV signale comme malveillant, à retirer tout de suite |
| `dependency` / `unverified_package` | `unverified_package` (DEP-014) : une dépendance directe de `package.json`, `pyproject.toml` ou `requirements.txt` qui n'existe pas sur npm ou PyPI (`high`), dont le nom est à une lettre d'un paquet populaire alors qu'elle est récente ou peu utilisée (`high`), ou qui est seulement récente ou presque inutilisée (`low`) |
| `dependency` / `depsdev_lookup` | `deprecated_package` (DEP-009, `medium`) : un paquet que son registre marque comme déprécié ou archivé, avec la raison donnée. `license_conflict` (DEP-015, `medium` ou `info`) : un paquet sous GPL ou AGPL. `refused_license` (DEP-015, `medium`) : un paquet dont votre [politique](#politique-de-licences) refuse la licence ou ne la permet pas. `unknown_license` (DEP-015, `info`) : pas de licence, une licence non standard, ou plusieurs sans dire comment elles se combinent. `unchecked_packages` (DEP-011, `info`) : les paquets que deps.dev ne couvre pas ou ne connaît pas |
| `dependency` / `scorecard_lookup` | `low_scorecard` (DEP-016, `info`) : une dépendance directe npm ou PyPI dont le dépôt a moins de 3 sur 10 chez [OpenSSF Scorecard](https://scorecard.dev), avec le score, sa date et les trois contrôles les plus faibles. `unmaintained_package` (DEP-009, `info`) : les dépendances directes dont le contrôle `Maintained` est à 0, en un constat par manifeste. `unchecked_packages` (DEP-011, `info`) : les dépendances directes sans dépôt GitHub connu ou sans score |
| `type_safety` / `type_patterns` | `any_usage` (TYP-001), `unsafe_cast` (TYP-002), `type_ignore` (TYP-003), `non_null_assertion` (TYP-004), `raw_generic` (TYP-013), `null_safety` (sans identifiant de règle) |
| `performance` / `performance_patterns` | `n_plus_one` (PERF-001), `nested_loops` (PERF-002, `low`, pas signalé pour une boucle interne sur un littéral, une constante ou une partie de l'élément de la boucle externe), `string_concat_in_loop` (PERF-004, pas pour une chaîne qui repart de zéro à chaque tour), `blocking_async` (PERF-005), `sort_in_loop` (PERF-011, pas pour le tri de l'élément de la boucle, ni dans un appel à `sys.exit` ou `process.exit`) |
| `api_contract` / `api_patterns` | `verb_in_url` (API-005), `unvalidated_input` (API-013, `medium`, Python, JavaScript et TypeScript : une route qui passe le corps, la requête ou les paramètres reçus tels quels à une base de données, à un shell ou au système de fichiers) |
| `api_contract` / `orphan_endpoints` | `orphan_endpoint` et `orphan_call` (API-002) : une route qu'aucun fichier contrôlé n'appelle, ou un appel qui ne correspond à aucune route |
| `data_privacy` / `pii_patterns` | `ssn`, `email_literal` (pas pour les domaines d'exemple ni l'utilisateur d'une URL sans mot de passe) et `credit_card` (PRIV-002), `pii_logging` (PRIV-001), `insecure_storage` (PRIV-005), `tracking_without_consent_check` (PRIV-007), `data_retention` (PRIV-008) |

Dans un fichier de test (un dossier `tests/`, `test/`, `__tests__/`, `fixtures/`, `testdata/` ou `essais/`, `conftest.py`, ou un nom comme `test_*.py`, `*_test.go`, `*_spec.rb`, `*.spec.ts`, `UserTest.java`), les résultats de `security_patterns`, `type_patterns`, `performance_patterns`, `api_patterns` et `orphan_endpoints` passent en `info` et finissent par `(test file)`, car les données de test contiennent exprès du code dangereux. Les secrets et les données personnelles y gardent leur gravité : commités dans un test, ils fuient quand même.

Les contrôles qui lisent le code ligne par ligne ignorent les lignes de plus de 2 000 caractères, et tous sauf `secret_scan` ignorent les lignes de commentaire. `security_patterns`, `type_patterns` et `pii_patterns` signalent chaque motif 20 fois au plus par fichier. La recherche `credit_card` n'a aucune de ces limites. Les métriques ignorent le contenu des chaînes, des expressions régulières, des gabarits et des commentaires, sauf le code d'un `${}`. Elles laissent de côté les fonctions dont les paramètres dépassent 10 000 caractères. Un fichier Python trop imbriqué pour que Python l'analyse, ou qui importe un nom à points de plus de 200 parties, reçoit les métriques des autres langages et n'entre pas dans le graphe d'imports.

`unvalidated_input` ne signale que les cas évidents. Il ne dit rien quand la route teste, convertit ou valide ce qu'elle reçoit (zod, class-validator, un schéma JSON, un modèle FastAPI), quand la fonction n'est pas écrite dans la route elle-même (JavaScript), ou quand la valeur vient d'un autre fichier : votre assistant juge ces cas. De même, `command_injection` laisse de côté une commande reçue en paramètre.

Certains contrôles ne voient que les fichiers que vous donnez. `circular_imports` et `orphan_endpoints` ont besoin des fichiers qui s'importent ou s'appellent entre eux : lancez-les sur un dossier ou sur le dépôt entier, pas sur un seul fichier.

Avec `base`, la révision git que donne `plan_review`, `osv_lookup`, `depsdev_lookup` et `scorecard_lookup` ne cherchent que les paquets qu'un fichier n'avait pas dans la même version à cette révision. Les autres ne sont ni signalés, ni envoyés. Un fichier de verrouillage nouveau est comparé au plus proche que son manifeste avait à cette époque : changer de gestionnaire de paquets ne change donc pas les paquets. Dans un projet qui n'existait pas, il est vérifié en entier. Tout autre fichier nouveau, ou illisible à cette révision, est vérifié en entier. Une dépendance de développement qui devient installée n'est revérifiée que pour sa licence. Une révision inconnue va dans `errors`. Sans `base`, et toujours en mode hébergé, tous les paquets sont vérifiés.

`osv_lookup` a besoin du réseau. Il lit `package.json`, `pubspec.yaml`, `requirements.txt`, `pyproject.toml` et `composer.json`, chaque fichier de verrouillage relu, et ceux du dossier le plus proche qui en a, en remontant depuis celui du manifeste : `npm-shrinkwrap.json`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `bun.lock`, `pubspec.lock`, `uv.lock`, `poetry.lock`, `pdm.lock` ou `composer.lock`, jusqu'à 32 Mio. Chaque paquet de ce fichier est cherché dans sa version installée, dépendances indirectes comprises, et le constat nomme ce fichier. En mode hébergé, envoyez-le avec le manifeste. Ces fichiers sont lus depuis la version 7.0.0 : les versions d'avant ne cherchent que ce que déclare le manifeste.

Pour PHP, il interroge aussi Packagist, dont les avis sont ceux que lit `composer audit`. OSV seul en manque la plupart : le 31 décembre 2026, sur les 276 paquets d'une application Laravel, il connaissait 1 des 21 paquets vulnérables, et 14 des 101 avis. Une vulnérabilité présente dans les deux bases compte une fois. Dans `composer.json`, seules les versions exactes sont cherchées. Sans `composer.lock`, `unchecked_packages` (DEP-011, `info`) nomme les paquets dont la version installée n'est pas connue. Une branche comme `dev-main` n'a pas de version à vérifier : le même constat nomme son paquet. Un paquet PHP qui n'existe que dans une image Docker n'est pas vu : copiez le `composer.lock` hors de l'image pour le vérifier.

Un paquet absent de tout fichier de verrouillage est cherché tel que le manifeste le déclare, comme une version exacte qui diffère de ce fichier et chaque version épinglée de `requirements.txt`, car pip ne lit aucun fichier de verrouillage. Dans les deux fichiers Python, il ne cherche que les versions exactes, comme `requests==2.19.0`, ou `requests = "2.19.0"` dans les tables de Poetry. Dans `package.json` et `pubspec.yaml`, il cherche `^1.2.3` et `~1.2.3` comme la version 1.2.3, qui peut être plus ancienne que celle que vous avez installée. Une plage comme `>=1.2.3` ou `==1.2.*` est ignorée, et un joker npm comme `1.x` est envoyé tel quel : ses vulnérabilités peuvent donc passer inaperçues.

Chaque paquet vulnérable donne un constat. Sa gravité est la plus haute de ses avis, lue dans son vecteur CVSS 3 ou 4 quand il ne donne que lui. Un avis qui n'a ni l'un ni l'autre, ou qui n'a pas pu être lu, compte comme `high`. Une vulnérabilité publiée sous plusieurs identifiants (GHSA, PYSEC, CVE) compte une fois. Le message liste les cinq plus urgentes avec leur CVE, leur gravité et la version corrigée dans votre série de versions, puis la première version qui les corrige toutes, et une priorité :

| Priorité | Quand |
| --- | --- |
| `fix now` (corriger maintenant) | Paquet malveillant, dans le catalogue KEV de la CISA, dans VulnCheck KEV si vous réglez un jeton, ou un score [EPSS](https://www.first.org/epss/) de 10 % ou plus |
| `plan` (planifier) | Toute autre vulnérabilité connue. Ce n'est pas une raison de l'ignorer |
| `unknown` (inconnue) | Un avis, le catalogue ou un score n'a pas pu être lu. `errors` dit pourquoi |

EPSS est la probabilité qu'une CVE soit exploitée dans les 30 prochains jours. Le seuil de 10 % (`EPSS_FIX_NOW`) a été choisi sur les fichiers de verrouillage de dix projets libres de 2021 à 2023, le 27 décembre 2026 : sur 1 249 paquets vulnérables, 78 l'atteignent, dont les 7 qui sont dans le catalogue KEV. Les vulnérabilités de même gravité sont triées par score EPSS, et les constats sur votre propre code passent avant celles sous 10 %. Un score bas ne baisse jamais une gravité, et un score absent est indiqué comme inconnu. Une CVE absente du catalogue peut quand même être exploitée : la CISA n'y met que ce qu'elle a confirmé.

`unverified_package` cherche les noms que les assistants IA inventent ou écrivent mal, et que des attaquants enregistrent. Avec `base`, la révision git que donne `plan_review`, il ne vérifie que les paquets ajoutés depuis ; sans elle, chaque dépendance directe, quelle que soit sa version. Un nom des paquets populaires livrés avec Aetheris (23 003 de npm, 15 000 de PyPI) est accepté tout de suite. Pour les autres, 200 au plus par lancement :

| Verdict | Quand |
| --- | --- |
| `high` | Le registre répond 404. Un nom dans un scope npm peut aussi être un paquet privé : le constat le dit |
| `high` | Une lettre ajoutée, oubliée, remplacée ou inversée par rapport à l'un des 3 000 noms les plus populaires, pour un nom de 5 lettres ou plus, et moins de 50 000 téléchargements le mois dernier ou une première version de moins de 30 jours |
| `low` | Moins de 30 jours et moins de 100 000 téléchargements le mois dernier, ou moins de 50 téléchargements quel que soit son âge |

Ces seuils ont été choisis le 27 décembre 2026, sur une quarantaine de manifestes de projets connus. Le constat donne l'âge, les téléchargements et le nom populaire. Les workspaces, les dossiers, les adresses Git et les paquets d'un registre privé sont écartés, et leurs noms ne sont pas envoyés. Quand un registre privé remplace le registre public, ou quand `.npmrc` contient un jeton pour npmjs.org, `errors` donne le nombre de noms non vérifiés. Un registre qui ne répond pas va aussi dans `errors` : il ne donne jamais de constat. Quand le service des téléchargements tombe en panne, un paquet existant ne peut pas être jugé : seul un paquet absent est signalé, et `errors` donne le nombre de paquets aux téléchargements inconnus. Quand le service répond mais n'a pas de compteur pour un paquet, son âge est encore jugé : à moins de 30 jours, il est signalé, en `low`, ou en `high` si son nom est à une lettre d'un nom populaire. Un manifeste du projet illisible arrête les recherches de son écosystème, car il peut contenir le nom d'un workspace. Le contrôle ne tourne pas en mode hébergé, qui ne voit pas vos réglages de registre. Il laisse de côté les dépendances indirectes, Dart et PHP.

`depsdev_lookup` a aussi besoin du réseau. Il interroge [deps.dev](https://deps.dev) sur les paquets npm et PyPI que trouve `osv_lookup` : une plage de versions qu'`osv_lookup` ignore n'est donc pas vérifiée non plus. deps.dev ne couvre ni Pub ni Packagist : les paquets Dart et PHP ne lui sont jamais envoyés, et `unchecked_packages` les nomme. Il nomme aussi les paquets que deps.dev ne connaît pas, comme les paquets privés. Un constat réunit toutes les versions d'un paquet dans un fichier. Les données de deps.dev sont sous [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr).

Déprécié veut dire que le registre le dit. Une vieille date de publication ne prouve rien et n'est pas signalée. Chaque paquet déprécié compte dans le score comme un constat `medium`, et les vieux projets en ont beaucoup : 93 des 1 000 paquets de la mesure ci-dessous.

La licence d'un paquet est comparée à celle que déclare votre projet : le premier `package.json` ou `pyproject.toml` qui en a une, en remontant depuis le dossier du fichier. Un conflit n'est pas un avis juridique : tout dépend de la façon dont vous utilisez et distribuez le paquet.

| Votre projet | Un paquet sous GPL ou AGPL |
| --- | --- |
| Licence permissive (MIT, BSD, Apache...) ou propriétaire (`UNLICENSED`, `Proprietary`) | `medium` |
| Copyleft faible (MPL, LGPL, EPL...) | `info` |
| Pas de licence, ou une qui n'est pas reconnue, comme `SEE LICENSE IN` | `info` |
| GPL ou AGPL | Pas signalé. Les versions de ces licences ne sont pas comparées |

`MIT OR GPL-3.0` n'est pas signalé, car vous pouvez choisir MIT. La LGPL et une GPL avec exception, comme Classpath, ne le sont pas non plus. Les dépendances de développement ne sont pas signalées pour leur licence, même avec une politique, mais un paquet n'est écarté que si les fichiers prouvent que rien d'autre n'en a besoin. Deux limites : un `poetry.lock` sans `groups` ni `category` ne dit pas quels paquets servent au développement, donc tous comptent comme installés. La version 1 de `yarn.lock` ne liste pas les workspaces : Aetheris les trouve avec les motifs du `package.json` à côté. S'il ne peut pas tous les trouver (un motif `**`, ou `packages/*` en mode hébergé), tous les paquets de ce fichier comptent comme installés.

#### Politique de licences

Pour décider vous-même, listez des licences dans un fichier `aetheris.toml` à la racine du projet :

```toml
[licenses]
refused = ["AGPL-3.0", "GPL-3.0"]
allowed = ["MIT", "Apache-2.0"]
```

Les deux listes sont facultatives et contiennent des [identifiants SPDX](https://spdx.org/licenses/), en majuscules ou en minuscules. `GPL-3.0` couvre aussi `GPL-3.0-only`, `GPL-3.0-or-later` et `GPL-3.0+`. La première ligne qui s'applique décide :

| Licence du paquet | Constat |
| --- | --- |
| Absente, non standard ou ambiguë | `unknown_license`, `info`, même si une liste la nomme |
| Dans `refused`, même si `allowed` l'a aussi | `refused_license`, `medium` |
| Dans `allowed` | Aucun |
| Hors de `allowed`, quand la liste existe | `refused_license`, `medium` |
| Toute autre, sans liste `allowed` | La comparaison avec la licence de votre projet, plus haut |

`MIT OR GPL-3.0` n'est refusé que si les deux le sont, et `MIT AND GPL-3.0` dès que l'une l'est. Une exception, comme Classpath, ne lève pas un refus. Le constat donne la licence et la liste qu'elle enfreint. Ce n'est pas un avis juridique. Quand le fichier est illisible, ou contient une clé inconnue ou une valeur fausse, `errors` dit que la politique n'est pas appliquée, et les autres constats restent.

Avec `base`, la politique ne vaut que pour les paquets ajoutés ou changés. Après l'avoir modifiée, lancez une revue sans `base`. En mode hébergé, envoyez `aetheris.toml` avec les fichiers de dépendances.

Aetheris utilise l'API stable `v3`, une requête par paquet. Le 27 décembre 2026, 1 000 paquets npm ont pris 5,8 secondes avec 16 requêtes à la fois, contre 3,0 secondes avec les lots de `v3alpha`, qui peut changer sans préavis.

`scorecard_lookup` a aussi besoin du réseau. [OpenSSF Scorecard](https://scorecard.dev) analyse chaque semaine environ 1,3 million de dépôts GitHub et note leurs pratiques de sécurité de 0 à 10 : maintenance, relecture du code, workflows de CI dangereux. Un paquet sans vulnérabilité connue peut quand même avoir un score bas. Le contrôle demande à [deps.dev](https://deps.dev) le dépôt que déclare chaque dépendance directe, puis à Scorecard le score de ce dépôt. Le constat est `info` et ne coûte aucun point dans le rapport. Le paquet déclare son dépôt et rien ne prouve ce lien : le message le dit.

Le seuil est de 3 sur 10 (`MIN_SCORE`), mesuré le 27 décembre 2026 sur les 1 000 paquets les plus utilisés de npm et de PyPI. Parmi ceux dont le dépôt est analysé :

| Paquets | Moins de 3 | Moins de 3,5 | Moins de 4 | Moins de 5 |
| --- | --- | --- | --- | --- |
| npm (799) | 14,4 % | 22,0 % | 44,1 % | 60,3 % |
| PyPI (671) | 4,2 % | 12,4 % | 20,6 % | 39,6 % |

Sur les 145 dépôts sous 3, 138 ont le contrôle `Maintained` à 0. Le message nomme les trois contrôles les plus faibles et, à score égal, ceux dont le risque est le plus élevé selon Scorecard. Un contrôle que Scorecard n'a pas pu évaluer est écarté.

`unmaintained_package` nomme les dépendances directes dont le contrôle `Maintained` est à 0, quel que soit leur score : Scorecard n'a presque pas vu d'activité sur 90 jours, ou le dépôt est archivé ou récent. Environ un tiers des paquets les plus utilisés sont dans ce cas, et beaucoup sont simplement finis : il n'y a donc qu'un constat `info` par manifeste.

L'absence de constat ne veut pas dire que le score est bon. `unchecked_packages` nomme les dépendances directes sans données :

- celles dont Scorecard n'analyse pas le dépôt, ou dont le score n'est pas concluant. Scorecard distingue les majuscules des minuscules : un paquet qui écrit son dépôt avec une autre casse passe donc pour non analysé ;
- celles qui ne déclarent aucun dépôt, ou un dépôt hors de GitHub, et celles que deps.dev ne connaît pas.

Quand un service ne répond pas, `errors` le dit. `scorecard_lookup` ne signale rien pour les paquets Dart et PHP, que `depsdev_lookup` liste, ni pour une dépendance sans version connue. La version est celle du fichier de verrouillage le plus proche, la plus haute quand il en contient plusieurs. Sans ce fichier, c'est celle qu'`osv_lookup` lit dans le manifeste, ou la version exacte des tables de Poetry.

Les dépendances directes sont celles de `dependencies`, `devDependencies` et `optionalDependencies` dans `package.json`, celles de `pyproject.toml` avec ses extras, ses groupes et les tables de Poetry et d'uv, et chaque version épinglée de `requirements.txt`, où rien ne distingue les directes des autres. Ce qui vient du projet lui-même ou d'une adresse est écarté : membres d'un workspace, dossiers et dépôts Git. Le fichier de verrouillage dit d'où vient chaque dépendance. Sans lui, le workspace déclaré dans `package.json`, `pnpm-workspace.yaml` ou `[tool.uv.workspace]` donne ses membres, même ceux que vous ne relisez pas. Quand vous relisez un fichier de verrouillage seul, le manifeste à côté de lui est lu.

Les données de Scorecard sont sous [CDLA Permissive 2.0](https://cdla.dev/permissive-2-0/), celles de deps.dev sous [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr).

### VulnCheck KEV (facultatif)

**Cette option utilise les données de [VulnCheck KEV](https://www.vulncheck.com/kev), le catalogue VulnCheck Known Exploited Vulnerabilities.** Elle est coupée tant que vous ne réglez pas `VULNCHECK_API_TOKEN`, le jeton d'un compte VulnCheck gratuit : voir [Installation](installation.md#ajouter-vulncheck-kev-facultatif). Un résultat dit alors quel catalogue contient la CVE : `actively exploited (CISA KEV)` ou `actively exploited (VulnCheck KEV)`. Une CVE présente dans les deux est indiquée comme CISA KEV.

VulnCheck liste bien plus de vulnérabilités que la CISA. Le 27 décembre 2026, voici combien de CVE des avis d'[OSV](https://osv.dev) étaient dans chaque catalogue :

| | CISA KEV | VulnCheck KEV | Seulement dans VulnCheck KEV |
| --- | --- | --- | --- |
| npm | 18 | 121 | 103 |
| PyPI | 24 | 126 | 102 |
| Pub | 0 | 0 | 0 |
| Total, chaque CVE comptée une fois | 41 | 245 | 204 |

La colonne VulnCheck a été comptée sur une copie publique du catalogue, pas sur un téléchargement depuis VulnCheck. Ses critères sont aussi plus larges : certaines entrées reposent sur des pots de miel ou sur un seul rapport, par exemple CVE-2019-11358 dans jQuery. Une telle CVE est aussi signalée comme `critical` : regardez sur quoi repose l'entrée avant de bloquer une version.

## Quels playbooks s'appliquent

Un playbook est une méthode de revue qu'un agent peut suivre. `get_rules` liste les playbooks d'un agent. `plan_review` dit lesquels conviennent à la revue en cours.

| Agent | Playbooks |
| --- | --- |
| `security` | `agentic-actions-auditor`, `differential-review`, `fp-check`, `insecure-defaults`, `sharp-edges`, `variant-analysis` |
| `qa_synthesis` | `fp-check`, `vulnerability-triage-brocards` |
| `dependency` | `vulnerability-triage-brocards` |
| `api_contract` | `sharp-edges` |
| `data_privacy` | `insecure-defaults` |

`plan_review` envoie l'agent `security` vers `differential-review` quand la revue porte sur un diff, et vers `agentic-actions-auditor` quand des fichiers de `.github/workflows/` sont à relire. Il envoie `qa_synthesis` vers `fp-check` et `vulnerability-triage-brocards`. Voir [Playbooks](playbooks.md).

## Préréglages

Un préréglage est un ensemble d'agents qui a un nom. Donnez ce nom à `plan_review` dans `preset`.

| Préréglage | Agents |
| --- | --- |
| `full` | Les 10 |
| `core` | `code_quality`, `architecture`, `security`, `metrics`, `dependency`, `qa_synthesis` |
| `security-audit` | `security`, `data_privacy`, `dependency`, `qa_synthesis` |
| `performance-review` | `performance`, `metrics`, `architecture`, `qa_synthesis` |
| `quick-scan` | `code_quality`, `security`, `qa_synthesis` |
| `compliance-gdpr`, `compliance-hipaa`, `compliance-pci` | `data_privacy`, `qa_synthesis` |
| `type-safety` | `type_safety`, `code_quality`, `qa_synthesis` |
| `api-review` | `api_contract`, `security`, `qa_synthesis` |
| `dependency-review` | `dependency`, `qa_synthesis` |
| `ai-generated-code` | `security`, `api_contract`, `dependency`, `qa_synthesis` |

## Langages

Le langage d'un fichier vient de son extension : Python, TypeScript, JavaScript, Java, Kotlin, Go, Rust, Dart, C#, PHP, Ruby, Swift, C et C++. Dans une page HTML, seuls les scripts écrits dans la page sont contrôlés, comme du JavaScript ; une page qui n'en a pas ne compte pas comme du code. Certains contrôles ne valent que pour quelques langages. Ceux du typage, par exemple, couvrent TypeScript, Python et Java.
