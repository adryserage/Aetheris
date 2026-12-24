# Sécurité

## Ce que le serveur lit et envoie

- Aetheris n'appelle jamais de fournisseur d'IA. C'est votre assistant qui raisonne, avec son propre fournisseur et sa propre politique de données. Ce fournisseur voit toujours ce que votre assistant lit, comme sans Aetheris.
- En mode local, le serveur ne lit que les fichiers du dossier du projet : `AETHERIS_ROOT` s'il est réglé, sinon le dossier où il démarre. Un chemin qui en sort, par `..` ou par un lien symbolique, est refusé. La seule exception est `root` : un outil peut viser un worktree git enregistré dans le dépôt du projet.
- En mode local, le seul appel réseau est le contrôle `osv_lookup` de l'agent des dépendances (`run_checks` avec `agent="dependency"`). Il envoie des noms de paquets, des écosystèmes et des versions à l'[API d'OSV](https://osv.dev). Aucun code source ne quitte votre machine.
- En [mode hébergé](hosted.md), le serveur ne lit aucun disque : il contrôle seulement le contenu des fichiers que votre assistant envoie, ne garde rien après la réponse et n'écrit jamais ni contenu ni chemin dans ses journaux.
- Les secrets trouvés par le contrôle `secret_scan` sont masqués dans tous les résultats.
- `aetheris install` modifie la configuration MCP de vos clients (Claude Code, Cursor, Claude Desktop). Il ajoute ou retire seulement l'entrée `aetheris`, et ne réécrit jamais un fichier qu'il ne peut pas lire.

## Signaler une vulnérabilité

Ne signalez pas une vulnérabilité dans une issue publique. Utilisez le signalement privé de GitHub :

1. Ouvrez l'[onglet Security](https://github.com/adryserage/aetheris/security) du dépôt et choisissez « Report a vulnerability », ou allez directement au [formulaire privé](https://github.com/adryserage/aetheris/security/advisories/new).
2. Décrivez le type de problème et ses conséquences, les fichiers touchés et la version, l'étiquette ou le commit, la configuration nécessaire pour le reproduire, et les étapes.

Seuls les mainteneurs voient le signalement. Il devient un avis de sécurité public une fois le correctif publié.

Vous recevez un accusé de réception dans les 48 heures et une évaluation dans les 7 jours. Le correctif d'une vulnérabilité confirmée suit en général dans les 30 jours. La recherche de bonne foi est protégée par la clause de [SECURITY.fr.md](https://github.com/adryserage/aetheris/blob/main/SECURITY.fr.md), qui donne aussi les versions prises en charge : la 6.x l'est, les versions précédentes ne le sont pas.
