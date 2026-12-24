# Politique de sécurité

English: [SECURITY.md](SECURITY.md)

## Versions prises en charge

| Version | Prise en charge |
| ------- | --------------- |
| 6.x     | Oui             |
| < 6.0   | Non             |

Les correctifs sortent dans une nouvelle version 6.x. Passez à la dernière avant de signaler un bogue.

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
- En mode local, le serveur ne lit que les fichiers du dossier du projet (`AETHERIS_ROOT`, ou le dossier où il démarre), ou d'un worktree git enregistré dans son dépôt quand un outil est appelé avec `root`. Tout autre chemin est refusé.
- En [mode hébergé](https://adryserage.github.io/Aetheris/fr/hosted/), le serveur ne lit aucun disque : il contrôle le contenu des fichiers que votre assistant envoie, et ne garde rien après la réponse.
- En mode local, le seul appel réseau est le contrôle `osv_lookup` de l'agent des dépendances (`run_checks` avec `agent="dependency"`), qui envoie des noms de paquets, des écosystèmes et des versions à l'[API d'OSV](https://osv.dev). Aucun code source ne quitte votre machine.
- Les secrets trouvés par le contrôle `secret_scan` de l'agent de sécurité sont masqués dans tous les résultats.
- `aetheris install` modifie la configuration MCP de vos clients (Claude Code, Cursor, Claude Desktop). Il ajoute ou retire seulement l'entrée `aetheris`, et ne réécrit jamais un fichier qu'il ne peut pas lire.
