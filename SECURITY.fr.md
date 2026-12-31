# Politique de sécurité

English: [SECURITY.md](SECURITY.md)

## Versions prises en charge

| Version | Prise en charge |
| ------- | --------------- |
| 7.x     | Oui             |
| < 7.0   | Non             |

Les correctifs sortent dans une nouvelle version 7.x. Passez à la dernière avant de signaler un bogue.

## Signaler une vulnérabilité

Ne signalez pas une vulnérabilité dans une issue publique : n'importe qui pourrait l'exploiter avant la sortie du correctif.

Signalez-la en privé avec GitHub : ouvrez l'[onglet Security](https://github.com/adryserage/aetheris/security) et choisissez « Report a vulnerability », ou allez directement au [formulaire privé](https://github.com/adryserage/aetheris/security/advisories/new). Seuls les mainteneurs voient le signalement. Il devient un avis de sécurité public une fois le correctif publié.

Indiquez :

- le type de problème et ses conséquences
- les chemins des fichiers touchés et la version, l'étiquette ou le commit
- la configuration nécessaire pour le reproduire
- les étapes pour le reproduire, et une preuve de concept si vous en avez une

### Délais de réponse

- Accusé de réception dans les 48 heures.
- Évaluation dans les 7 jours.
- Correctif pour une vulnérabilité confirmée, en général dans les 30 jours.

Votre nom est cité dans les notes de release si vous le souhaitez.

### Recherche de bonne foi

Nous considérons comme autorisée la recherche en sécurité menée de bonne foi. Nous n'engagerons pas de poursuites contre les personnes qui évitent les atteintes à la vie privée, la destruction de données et les interruptions de service, qui n'utilisent que des comptes à elles ou qu'elles ont le droit d'utiliser, et qui n'exploitent pas une vulnérabilité au-delà de ce qu'il faut pour la démontrer.

## Ce qu'Aetheris fait de votre code

- Aetheris n'appelle jamais de fournisseur d'IA. C'est votre assistant qui raisonne, avec son propre fournisseur et sa propre politique de données.
- En mode local, le serveur ne lit que les fichiers du dossier du projet (`AETHERIS_ROOT`, ou le dossier où il démarre), ou d'un worktree git enregistré dans son dépôt quand un outil est appelé avec `root`. Tout autre chemin est refusé. Les seuls fichiers lus ailleurs sont les réglages de registre décrits plus bas.
- En [mode hébergé](https://adryserage.github.io/aetheris/fr/hosted/), le serveur ne lit aucun disque : il contrôle le contenu des fichiers que votre assistant envoie, et ne garde rien d'eux après la réponse.
- En mode local, les seuls appels réseau sont ceux des contrôles `osv_lookup`, `depsdev_lookup`, `scorecard_lookup` et `unverified_package` de l'agent des dépendances (`run_checks` avec `agent="dependency"`, ou `aetheris check`) et de `check_reachability`. `osv_lookup` et `check_reachability` envoient des noms de paquets, des écosystèmes et des versions, puis les identifiants des avis trouvés, à l'[API d'OSV](https://osv.dev). `osv_lookup` envoie aussi le nom des paquets PHP, paquets privés compris et sans leur version, à l'[API de Packagist](https://packagist.org/apidoc). Quand un paquet a une CVE, ils envoient les identifiants CVE à l'[API EPSS](https://www.first.org/epss/) de FIRST et téléchargent en entier le [catalogue KEV de la CISA](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) : la CISA n'apprend donc rien de votre projet. Si vous réglez `VULNCHECK_API_TOKEN`, ils téléchargent aussi en entier le catalogue [VulnCheck KEV](https://www.vulncheck.com/kev) : VulnCheck reçoit votre jeton, et rien sur votre projet. `depsdev_lookup` envoie l'écosystème, le nom et la version de chaque paquet npm et PyPI, paquets de développement et paquets privés compris, à l'[API de deps.dev](https://docs.deps.dev/api/v3/) de Google, une requête par paquet. Les paquets Dart et PHP ne lui sont pas envoyés. Ses données viennent de [deps.dev](https://deps.dev), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr). `scorecard_lookup` demande à la même API quel dépôt déclare chaque dépendance directe npm et PyPI, puis envoie seulement le nom `owner/repo` de ce dépôt GitHub à l'[API d'OpenSSF Scorecard](https://scorecard.dev), `api.scorecard.dev`. Avec `base`, la révision git de la revue, `run_checks` n'envoie que les paquets ajoutés ou changés depuis, et à deps.dev ceux qui ne servent plus seulement au développement. La politique de licences d'`aetheris.toml` est lue sur votre machine et n'est jamais envoyée. Aucun code source ne quitte votre machine.
- `unverified_package` envoie le nom des dépendances directes qu'il ne connaît pas, sans leur version, 200 au plus par lancement : ceux de npm à `api.npmjs.org` et `registry.npmjs.org`, ceux de Python à `pypistats.org` et `pypi.org`. Un nom de la liste des paquets populaires livrée avec Aetheris n'est jamais envoyé. Un paquet de votre projet, un dossier, une adresse Git ou un paquet qu'un registre privé peut fournir ne l'est pas non plus : `errors` donne alors le nombre de noms écartés, pas les noms. Quand un manifeste du projet est illisible, aucun nom de son écosystème n'est envoyé.
- Pour connaître vos registres privés, `unverified_package` lit les réglages npm, Yarn, pnpm, Bun, pip, uv, PDM, Poetry et Pipenv du projet, jusqu'à la racine de son dépôt Git, et, hors du projet, ceux de votre machine : `.npmrc`, `.yarnrc`, `.yarnrc.yml`, `.bunfig.toml`, `pip.conf`, `uv.toml` et le `config.toml` de PDM dans votre dossier personnel, `/etc`, le dossier où npm est installé et l'environnement virtuel, et les variables de ces outils. Il ne retient que l'adresse de chaque registre et la présence d'un jeton. Aucune valeur ne va dans un résultat, une erreur, le cache ou le réseau. Un réglage qu'il ne peut pas lire compte comme privé. Il ne cherche pas de registre dans les fichiers de verrouillage, ni dans les fichiers « requirements » que `requirements.txt` n'inclut pas.
- En mode local, les réponses de ces services sont gardées 24 heures dans un seul fichier SQLite, `lookups-2.sqlite3`, qui ne contient que des noms de paquets, des versions, des noms de dépôts et des données publiques à leur sujet (vulnérabilités, dépréciation, licences, scores). Il est dans `$XDG_CACHE_HOME/aetheris` ou `~/.cache/aetheris` sous Linux, `~/Library/Caches/aetheris` sous macOS et `%LOCALAPPDATA%\aetheris\Cache` sous Windows, jamais dans le projet. Sans réseau, les contrôles utilisent des réponses de 30 jours au plus, et `errors` donne leur âge ; seul `unverified_package` n'en utilise aucune, et dit quels services n'ont pas répondu. Réglez `AETHERIS_CACHE_DIR` sur un autre dossier, ou sur `off` pour ne rien garder. Pour effacer le cache, supprimez ce dossier.
- Les secrets trouvés par le contrôle `secret_scan` de l'agent de sécurité sont masqués dans tous les résultats.
- `aetheris install` modifie la configuration MCP de vos clients (Claude Code, Cursor, Claude Desktop). Il ajoute ou retire seulement l'entrée `aetheris`, et ne réécrit jamais un fichier qu'il ne peut pas lire.
