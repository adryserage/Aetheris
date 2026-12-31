---
template: home.html
title: Règles et contrôles de revue de code pour votre assistant IA
description: Aetheris est un serveur MCP qui donne à Claude Code, Cursor et tout client MCP 157 règles de revue de code et 17 contrôles sans IA. Sans clé d'API.
hide: [navigation, toc]
t:
  hero:
    title: Votre IA relit le code. Aetheris lui donne les règles.
    lead: Un serveur MCP pour Claude Code, Cursor et tout client MCP. Il réunit 157 règles de revue et 17 contrôles sans IA, gratuitement et sans clé d'API.
    docs: Lire la documentation
    copy: Copier
    copied: Copié
    ring: Un anneau de 157 traits, un par règle de revue, en dix arcs, un par agent, autour du fichier à relire.
  plan:
    title: Tout part de ce que vous avez changé
    text: "Vous demandez une revue. Votre assistant appelle `plan_review`, qui lit le diff git et choisit les agents utiles, chacun avec sa raison. Ici, il en choisit neuf sur dix : aucune route n'a changé, donc l'agent des contrats d'API reste à l'écart."
    said: Relis mes changements avec Aetheris.
  rules:
    title: Chaque agent apporte ses règles
    text: "`get_rules` dit quoi chercher, quelle est la gravité, et ce qui est correct et ne doit pas être signalé. Votre assistant lit votre code d'après ce texte."
  checks:
    title: La part mécanique se passe d'IA
    text: "`run_checks` exécute du code ordinaire. Les mêmes fichiers donnent toujours les mêmes constats."
    findings:
      - {rule: SEC-005, severity: critical, text: Clé d'accès AWS dans le code}
      - {rule: SEC-006, severity: medium, text: Mot de passe haché en MD5}
      - {rule: SEC-001, severity: high, text: SQL construit en collant des chaînes}
      - {rule: DEP-001, severity: high, text: "requests 2.19.0 a 10 vulnérabilités connues"}
  report:
    title: Un seul rapport, une seule note
    text: "`synthesize_report` fusionne les doublons, trie par gravité et note le changement. Un constat critique coûte 15 points, deux élevés 16, un moyen 3, ce qui laisse ce changement à 66."
    outro: C'est une vraie exécution sur un petit fichier, avec le paquet que vous installez. Les constats que votre assistant ajoute en lisant le code comptent de la même façon.
  agents:
    title: Dix agents, 157 règles
    text: Chaque barre est une règle. Plus elle est haute, plus l'écart est grave. Survolez-en une pour la lire, ouvrez-la pour le texte complet.
    count: règles
    names:
      security: [Sécurité, "Injections, contrôle d'accès défaillant, secrets exposés, cryptographie faible."]
      code_quality: [Qualité du code, "Erreurs avalées, code mort, fonctions qui en font trop."]
      metrics: [Métriques, "Taille et complexité, fichier par fichier."]
      data_privacy: [Données personnelles, "Données dans les journaux, consentement, conservation."]
      api_contract: [Contrat d'API, "Routes que rien n'appelle, appels vers des routes absentes."]
      dependency: [Dépendances, "Vulnérabilités connues, paquets dépréciés ou inactifs, licences que vous refusez, versions et verrouillages."]
      performance: [Performance, "Requêtes en boucle, appels bloquants."]
      architecture: [Architecture, "Imports circulaires, couches qui débordent."]
      type_safety: [Typage, "Conversions risquées, erreurs de type masquées."]
      qa_synthesis: [Synthèse QA, "Réunit ce que les neuf autres ont trouvé et juge l'ensemble."]
  proof:
    title: Dix-sept contrôles sans IA
    text: C'est du Python ordinaire qui lit vos fichiers. Chaque constat porte l'identifiant de la règle concernée, et votre assistant le confirme en lisant le code.
    more: Ce que signale chaque contrôle
    list:
      - [secret_scan, security, "Clés de fournisseurs, jetons et clés privées, masqués dans le résultat"]
      - [security_patterns, security, "Injection SQL et de commandes, XSS, eval, cryptographie et aléa faibles"]
      - [hidden_git_repository, security, "Un dépôt git déguisé en dossier ordinaire"]
      - [osv_lookup, dependency, "Vulnérabilités connues, celles des attaques en premier"]
      - [unverified_package, dependency, "Paquets qui n'existent pas ou en imitent un populaire"]
      - [depsdev_lookup, dependency, "Paquets dépréciés, licences que vous refusez ou qui ne vont pas avec la vôtre"]
      - [scorecard_lookup, dependency, "Dépendances directes au score OpenSSF Scorecard bas ou sans activité récente"]
      - [manifest_parse, dependency, "Manifestes illisibles"]
      - [circular_imports, architecture, "Fichiers Python, JavaScript et TypeScript qui s'importent en boucle"]
      - [metric_thresholds, code_quality, "Fonctions trop longues, trop imbriquées ou trop complexes"]
      - [duplicate_blocks, code_quality, "Blocs répétés dans un fichier"]
      - [file_metrics, metrics, "Lignes, complexité et imbrication de chaque fichier"]
      - [type_patterns, type_safety, "Any, conversions risquées, erreurs masquées"]
      - [performance_patterns, performance, "Requêtes en boucle, appels bloquants dans du code asynchrone"]
      - [orphan_endpoints, api_contract, "Routes sans appelant, appels sans route"]
      - [api_patterns, api_contract, "Valeurs reçues et utilisées sans contrôle, verbes dans les URL"]
      - [pii_patterns, data_privacy, "Numéros de carte, courriels et données personnelles dans les journaux"]
  privacy:
    title: Aetheris n'envoie votre code nulle part
    text: "Aetheris n'appelle jamais de modèle d'IA. En mode local, il lit le dossier de votre projet et n'appelle le réseau que pour vérifier vos paquets : dans OSV, Packagist pour PHP, CISA KEV, EPSS et, si vous lui donnez un jeton, VulnCheck KEV pour les vulnérabilités, dans les registres npm et PyPI pour s'assurer qu'un paquet peu connu existe et sert, dans deps.dev pour les paquets dépréciés et les licences, et dans OpenSSF Scorecard pour la santé de vos dépendances directes. Pour la revue d'un diff, il ne vérifie que les paquets ajoutés ou changés. Les noms de vos registres privés ne sont jamais envoyés à npm ni à PyPI. Il envoie les identifiants des vulnérabilités trouvées, les noms `owner/repo` des dépôts, et ceci pour chaque paquet :"
    inside: Votre machine
    items: [Votre code source, Les secrets trouvés, Les constats et le rapport]
    outside: Bases publiques
    note: Le fournisseur de votre assistant voit toujours ce que votre assistant lit, comme sans Aetheris.
    more: Sécurité et confidentialité en détail
  playbooks:
    title: Sept méthodes de professionnels de la sécurité
    text: Une règle dit quoi chercher. Un playbook dit comment s'y prendre, étape par étape. Ils sont adaptés des Trail of Bits Skills, sous licence CC BY-SA 4.0, et le plan indique à votre assistant quand en suivre un.
    list:
      - [Revue différentielle, "Mesurer le risque qu'ajoute un diff"]
      - [Vérification des faux positifs, "Prouver un constat avant de le signaler"]
      - [Analyse de variantes, "Un bogue confirmé, trouver les semblables"]
      - [Réglages par défaut dangereux, "Secrets de secours, protections qui s'ouvrent en cas de panne"]
      - [Pièges d'utilisation, "Les API faciles à mal utiliser"]
      - [Audit des actions agentiques, "Les agents IA lancés dans GitHub Actions"]
      - [Tri des vulnérabilités, "Décider si un signalement mérite du travail"]
    more: Lire les playbooks
  install:
    title: Une commande, puis demandez
    text: Installez uv, lancez ceci une fois et redémarrez votre assistant. La commande trouve seule Claude Code, Cursor et Claude Desktop.
    by_hand: Ou configurez-le à la main
    other: Tout client MCP
    other_text: Lancez cette commande comme serveur stdio.
    hosted: Partager une instance avec une équipe
    hosted_text: Les sept mêmes outils par HTTP, avec un jeton ou OAuth. Le serveur hébergé ne lit aucun disque et ne conserve rien.
    hosted_link: Mode hébergé
  limits:
    title: Ce qu'il ne fait pas
    list:
      - [Il ne fait pas la revue seul., "Votre assistant lit le code et écrit la revue. Un meilleur modèle donne une meilleure revue."]
      - [Il ne prouve pas que votre code est sûr., "Les contrôles sont des heuristiques. Ils manquent des choses, et certains constats sont sans gravité."]
      - [Il ne corrige rien., "Il renvoie des constats. Votre assistant peut les corriger si vous le demandez."]
      - [Il ne lit pas tous les langages aussi finement., "Quatorze langages sont reconnus. Les contrôles de typage couvrent TypeScript, Python et Java."]
  docs:
    title: Documentation
  footer: Logiciel libre sous licence Apache 2.0
---

La documentation est en anglais et en français. Votre assistant reçoit les 157 règles en anglais, depuis les mêmes fichiers que les pages de ce site, qui en donnent aussi la traduction. Ces pages suivent la branche `main` : le [journal des changements](https://github.com/adryserage/aetheris/blob/main/CHANGELOG.fr.md) liste sous `[Unreleased]` ce qui n'est pas encore publié, et la page [Installation](installation.md#mettre-a-jour-et-lancer-une-version-pas-encore-publiee) dit comment l'utiliser dès maintenant.

| Page | Contenu |
| --- | --- |
| [Installation](installation.md) | Installation automatique ou à la main, dossier du projet, lancer `main` ou un clone, problèmes courants |
| [Déroulé d'une revue](review-flow.md) | Les outils dans l'ordre, sur un exemple réel |
| [Outils](tools.md) | Arguments, valeurs par défaut, résultats et limites de chaque outil |
| [Agents](agents.md) | Les 10 agents, leurs contrôles, les préréglages et les langages |
| [Règles](rules/index.md) | Le texte complet de chaque règle |
| [Playbooks](playbooks.md) | Les 7 méthodes de revue et leur origine |
| [Contrôles en CI](ci.md) | Les mêmes contrôles sans assistant, et GitHub Code Scanning |
| [Mode hébergé](hosted.md) | Une instance partagée par HTTP : configuration, authentification, limites |
| [Architecture](architecture.md) | La construction du paquet, avec un schéma interactif |
| [Sécurité](security.md) | Ce que le serveur lit et envoie, et comment signaler une vulnérabilité |
| [Contribuer](contributing.md) | Bogues, faux positifs, nouvelles règles |
| [Publier une version](releasing.md) | Comment une version est publiée |
