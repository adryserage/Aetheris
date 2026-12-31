---
title: "Partager le serveur MCP en équipe, en HTTP"
description: "Une instance d'Aetheris partagée en MCP streamable HTTP : installation, configuration, authentification par jeton Bearer ou OAuth, et limites."
---

# Mode hébergé

`aetheris serve --http` sert les sept mêmes outils en MCP streamable HTTP : une seule instance peut servir plusieurs personnes ou machines. Un serveur hébergé ne lit jamais de disque : votre assistant lui envoie le contenu des fichiers à contrôler.

Sur votre propre machine, utilisez le [serveur stdio](installation.md). Le mode hébergé ne sert que si vous gérez une instance partagée derrière un proxy inverse.

## Installation

Installez le paquet avec l'extra `hosted`, qui ajoute le SDK Sentry pour les rapports d'erreur. Le serveur HTTP vient avec la dépendance `mcp`.

```bash
pip install "adryserage-aetheris[hosted]"
aetheris serve --http
```

Ou construisez l'image Docker depuis un clone du dépôt :

```bash
docker build -t aetheris-hosted .
docker run --env-file aetheris.env -p 8080:8080 aetheris-hosted
```

L'image lance `aetheris serve --http` avec un utilisateur sans privilège (UID 10001) et écoute sur le port 8080. Elle contient `curl` pour les contrôles de santé du conteneur.

## Configuration

Le serveur lit sa configuration dans les variables d'environnement au démarrage. Une variable absente ou invalide l'arrête avec le code 2 et un message qui nomme la variable, jamais sa valeur.

| Variable | Obligatoire | Rôle |
| --- | --- | --- |
| `AETHERIS_PUBLIC_URL` | oui | Adresse publique du serveur telle que les clients la voient, comme `https://mcp.example.com/aetheris`. Elle doit être en `https`, sauf sur `localhost` ou `127.0.0.1`, sans paramètres ni fragment. |
| `AETHERIS_ALLOWED_HOSTS` | oui | Noms d'hôte acceptés dans les en-têtes `Host` et `Origin`, séparés par des virgules, comme `mcp.example.com,localhost`. |
| `MCP_TOKEN` | oui | Clé de service, 32 caractères au moins. Une requête qui l'envoie comme jeton Bearer est acceptée. |
| `OAUTH_ISSUER` | oui | Origine du serveur d'autorisation OAuth, comme `https://mcp.example.com`. Mêmes règles d'adresse que `AETHERIS_PUBLIC_URL`. |
| `PORT` | non | Port d'écoute. Par défaut : `8080`. |
| `SENTRY_DSN` | non | Active les rapports d'erreur vers Sentry ou un service compatible. Sans elle, rien n'est envoyé. |
| `SENTRY_ENVIRONMENT` | non | Nom d'environnement envoyé avec les erreurs. Par défaut : `production`. |
| `SOURCE_COMMIT` | non | Nom de version envoyé avec les erreurs, comme le commit déployé. |

Le chemin de `AETHERIS_PUBLIC_URL` (`/aetheris` dans l'exemple) est retiré des requêtes reçues. Le serveur répond aux mêmes routes, que votre proxy garde ce préfixe ou le retire.

## Routes

| Route | Authentification | Réponse |
| --- | --- | --- |
| `GET /health` | aucune | `{"status": "ok"}`, pour les contrôles de santé. |
| `GET /.well-known/oauth-protected-resource` | aucune | Métadonnées de la ressource protégée ([RFC 9728](https://www.rfc-editor.org/rfc/rfc9728)) |
| `GET /.well-known/oauth-protected-resource/mcp` | aucune | Les mêmes métadonnées |
| `/mcp` | jeton Bearer | Le point d'accès MCP, sans état, avec des réponses en JSON |

Les métadonnées nomment `<base>/mcp` comme ressource et `OAUTH_ISSUER` comme seul serveur d'autorisation.

## Authentification

Chaque requête vers `/mcp` demande un en-tête `Authorization: Bearer <token>`. Le serveur accepte le jeton dans deux cas :

- Il est égal à `MCP_TOKEN`. La comparaison se fait en temps constant.
- Le serveur d'autorisation confirme qu'une session active lui correspond. Aetheris appelle `GET <OAUTH_ISSUER>/api/auth/mcp/get-session` avec le jeton et accepte une réponse JSON qui a un `userId` et pas de `accessTokenExpiresAt` dépassé.

La réponse est gardée 60 secondes sous l'empreinte SHA-256 du jeton : un jeton révoqué peut donc encore passer pendant une minute au plus. Quand le serveur d'autorisation ne répond pas en 10 secondes ou répond par une erreur 5xx, la requête est refusée et rien n'est gardé.

La vérification de session ne dit pas à quel compte appartient le jeton : toute session active sur le serveur d'autorisation ouvre l'instance hébergée. Réservez ce serveur aux personnes qui doivent utiliser Aetheris.

Une requête sans jeton valide reçoit une réponse 401 avec `WWW-Authenticate: Bearer resource_metadata="<base>/.well-known/oauth-protected-resource"` (plus `error="invalid_token"` quand un jeton a été envoyé), pour qu'un client MCP trouve où se connecter.

## Connecter un client

Donnez à votre client l'URL publique suivie de `/mcp`. Avec la clé de service :

```bash
claude mcp add --transport http aetheris https://mcp.example.com/aetheris/mcp --header "Authorization: Bearer <MCP_TOKEN>"
```

Sans l'en-tête, un client qui gère OAuth trouve le serveur d'autorisation dans la réponse 401 et ouvre la page de connexion.

## Les outils en mode hébergé

Les sept outils gardent leur nom, et le [déroulé d'une revue](review-flow.md) ne change pas. Trois outils reçoivent le contenu des fichiers au lieu de chemins sur le disque :

| Outil | Arguments en mode hébergé | Différence avec stdio |
| --- | --- | --- |
| `plan_review` | `files` (chacun avec un `path` et, au besoin, son `content`), `preset`, `agents` | Ni `scope`, ni `base`, ni `paths` : il n'y a ni git ni disque. Les agents sont choisis d'après les noms de fichiers envoyés, et d'après les contenus joints. |
| `run_checks` | `agent`, `files` (chacun avec un `path` et son `content` complet) | Pas de `base` : tous les paquets des fichiers sont vérifiés. Les contrôles portent sur les contenus envoyés. Pour `dependency`, envoyez aussi `aetheris.toml` si le projet a une [politique de licences](agents.md#politique-de-licences). |
| `check_reachability` | `package`, `version`, `ecosystem`, `files` (chacun avec un `path` et son `content` complet), `import_names` | Ni `base`, ni `root`. La recherche ne porte que sur les fichiers envoyés : envoyez tous ceux qui nomment le paquet, son manifeste et son fichier de verrouillage. |

`list_agents`, `get_rules`, `get_playbook` et `synthesize_report` prennent les mêmes arguments que dans [Outils](tools.md).

Un chemin envoyé n'est qu'une étiquette. Il doit être relatif, sans `..`, sans octet NUL et sans lettre de lecteur. `run_checks` et `check_reachability` refusent deux fois le même chemin dans un appel ; `plan_review` le compte une fois.

## Limites

- 100 fichiers au plus par appel à `plan_review`, `run_checks` ou `check_reachability`.
- 1 Mio au plus par fichier. Un fichier dont le contenu a l'air binaire est ignoré.
- 4 Mio au plus par corps de requête. Une requête plus grosse reçoit une réponse 413.

Découpez une revue plus grosse en plusieurs appels à `run_checks`.

## Contrôle des requêtes

- Un en-tête `Host` absent de `AETHERIS_ALLOWED_HOSTS` reçoit une réponse 421, ce qui bloque le « DNS rebinding ».
- Un en-tête `Origin` de navigateur absent de la liste reçoit une réponse 403.

## Ce que le serveur garde et journalise

- Rien de ce que vous envoyez n'est stocké. Chaque requête est traitée seule, et le contenu des fichiers est oublié une fois la réponse envoyée.
- Les journaux ne contiennent jamais ni contenu ni chemin de fichier. Pour chaque appel à `run_checks`, le serveur note l'agent, le nombre de fichiers, leur taille totale et la durée. Pour `check_reachability`, il note la même chose sans agent, et jamais le paquet. Le journal d'accès est coupé.
- Les rapports d'erreur, quand `SENTRY_DSN` est réglé, ne gardent que la méthode HTTP et l'adresse sans ses paramètres. Ils n'ont ni utilisateur, ni fil d'événements, ni variables locales : les fichiers envoyés n'y arrivent jamais.
- En mode hébergé, les seuls appels sortants, à part la vérification de session, sont ceux des contrôles `osv_lookup`, `depsdev_lookup` et `scorecard_lookup` de l'agent des dépendances et de `check_reachability` : noms de paquets, écosystèmes, versions et identifiants d'avis vers l'[API d'OSV](https://osv.dev), noms des paquets PHP vers l'[API de Packagist](https://packagist.org/apidoc), identifiants CVE vers l'[API EPSS](https://www.first.org/epss/), téléchargement du [catalogue KEV de la CISA](https://www.cisa.gov/known-exploited-vulnerabilities-catalog), et écosystème, nom et version des paquets npm et PyPI vers l'[API de deps.dev](https://docs.deps.dev/api/v3/). `scorecard_lookup` envoie le nom `owner/repo` des dépôts GitHub que déclarent les paquets directs à l'[API d'OpenSSF Scorecard](https://scorecard.dev), `api.scorecard.dev` : envoyez le fichier de verrouillage, ou les manifestes de tout le workspace, pour qu'il écarte vos membres privés. Le contenu d'`aetheris.toml` ne va à aucun service. Les données publiques sur les vulnérabilités (avis, catalogue, scores EPSS) sont gardées 24 heures en mémoire ; les paquets que vous envoyez, leurs dépôts et ce que deps.dev en dit ne le sont pas, et rien n'est écrit sur le disque. `unverified_package`, qui interroge les registres npm et PyPI en mode local, ne tourne pas ici : le serveur ne voit pas les réglages de vos registres privés, et pourrait envoyer leurs noms. Quand des paquets sont hors de la liste des paquets populaires, `errors` le dit. L'option VulnCheck KEV est toujours coupée : le serveur ignore `VULNCHECK_API_TOKEN`, pour que son jeton ne serve pas à tous les utilisateurs.
