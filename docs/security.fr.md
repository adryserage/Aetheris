# Sécurité

## Ce que le serveur lit et envoie

- Aetheris n'appelle jamais de fournisseur d'IA. C'est votre assistant qui raisonne, avec son propre fournisseur et sa propre politique de données. Ce fournisseur voit toujours ce que votre assistant lit, comme sans Aetheris.
- En mode local, le serveur ne lit que les fichiers du dossier du projet : `AETHERIS_ROOT` s'il est réglé, sinon le dossier où il démarre. Un chemin qui en sort, par `..` ou par un lien symbolique, est refusé. Il y a deux exceptions : avec `root`, un outil peut viser un worktree git enregistré dans le dépôt du projet, et l'agent des dépendances lit les réglages de registre de votre machine, décrits plus bas.
- En mode local, les seuls appels réseau sont ceux des contrôles `osv_lookup` et `unverified_package` de l'agent des dépendances (`run_checks` avec `agent="dependency"`). `osv_lookup` envoie des noms de paquets, des écosystèmes et des versions, puis les identifiants des avis trouvés, à l'[API d'OSV](https://osv.dev). Quand un paquet a une CVE, il envoie les identifiants CVE à l'[API EPSS](https://www.first.org/epss/) de FIRST et télécharge en entier le [catalogue KEV de la CISA](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) : la CISA n'apprend donc rien de votre projet. Aucun code source ne quitte votre machine.
- `unverified_package` envoie le nom des dépendances directes qu'il ne connaît pas, sans leur version, 200 au plus par lancement : ceux de npm à `api.npmjs.org` et `registry.npmjs.org`, ceux de Python à `pypistats.org` et `pypi.org`. Un nom de la liste des paquets populaires livrée avec Aetheris n'est jamais envoyé. Un paquet de votre projet, un dossier, une adresse Git ou un paquet qu'un registre privé peut fournir ne l'est pas non plus : `errors` donne alors le nombre de noms écartés, pas les noms. Quand un manifeste du projet est illisible, aucun nom de son écosystème n'est envoyé.
- Pour connaître vos registres privés, `unverified_package` lit les réglages npm, Yarn, pnpm, Bun, pip, uv, PDM et Poetry du projet et, hors du projet, ceux de votre machine : `.npmrc`, `.yarnrc`, `.yarnrc.yml`, `.bunfig.toml`, `pip.conf` et `uv.toml` dans votre dossier personnel, `/etc` et l'environnement virtuel, et les variables de ces outils. Il ne retient que l'adresse de chaque registre et la présence d'un jeton. Aucune valeur ne va dans un résultat, une erreur, le cache ou le réseau. Un réglage qu'il ne peut pas lire compte comme privé.
- En mode local, les réponses de ces services sont gardées 24 heures dans un seul fichier SQLite, `lookups-1.sqlite3`, qui ne contient que des noms de paquets, des versions et des données publiques à leur sujet. Il est dans `$XDG_CACHE_HOME/aetheris` ou `~/.cache/aetheris` sous Linux, `~/Library/Caches/aetheris` sous macOS et `%LOCALAPPDATA%\aetheris\Cache` sous Windows, jamais dans le projet. Sans réseau, `osv_lookup` utilise des réponses de 30 jours au plus, et `errors` donne leur âge ; `unverified_package` n'en utilise pas, et dit quels services n'ont pas répondu. Réglez `AETHERIS_CACHE_DIR` sur un autre dossier, ou sur `off` pour ne rien garder. Pour effacer le cache, supprimez ce dossier.
- En [mode hébergé](hosted.md), le serveur ne lit aucun disque : il contrôle seulement le contenu des fichiers que votre assistant envoie, ne garde rien d'eux après la réponse et n'écrit jamais ni contenu ni chemin dans ses journaux.
- Les secrets trouvés par le contrôle `secret_scan` sont masqués dans tous les résultats.
- `aetheris install` modifie la configuration MCP de vos clients (Claude Code, Cursor, Claude Desktop). Il ajoute ou retire seulement l'entrée `aetheris`, et ne réécrit jamais un fichier qu'il ne peut pas lire.

## Signaler une vulnérabilité

Ne signalez pas une vulnérabilité dans une issue publique. Utilisez le signalement privé de GitHub :

1. Ouvrez l'[onglet Security](https://github.com/adryserage/aetheris/security) du dépôt et choisissez « Report a vulnerability », ou allez directement au [formulaire privé](https://github.com/adryserage/aetheris/security/advisories/new).
2. Décrivez le type de problème et ses conséquences, les fichiers touchés et la version, l'étiquette ou le commit, la configuration nécessaire pour le reproduire, et les étapes.

Seuls les mainteneurs voient le signalement. Il devient un avis de sécurité public une fois le correctif publié.

Vous recevez un accusé de réception dans les 48 heures et une évaluation dans les 7 jours. Le correctif d'une vulnérabilité confirmée suit en général dans les 30 jours. La recherche de bonne foi est protégée par la clause de [SECURITY.fr.md](https://github.com/adryserage/aetheris/blob/main/SECURITY.fr.md), qui donne aussi les versions prises en charge : la 7.x l'est, les versions précédentes ne le sont pas.
