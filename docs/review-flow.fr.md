---
title: "Comment se déroule une revue de code par IA"
description: "Les outils que votre assistant appelle pendant une revue de code, dans l'ordre et sur un exemple réel : plan, règles, playbooks, contrôles, puis rapport."
---

# Déroulé d'une revue

Votre assistant fait une revue avec cinq des sept outils, dans un ordre fixe. Le serveur envoie ces instructions au client à la connexion.

```text
plan_review -> get_rules / get_playbook -> run_checks -> synthesize_report
```

(`list_agents` est facultatif. Il liste les agents et les préréglages sans rien planifier. `check_reachability` ne sert que si une dépendance a une vulnérabilité connue.)

1. `plan_review` choisit les fichiers et les agents à lancer, avec une raison pour chacun.
2. Pour chaque agent, `get_rules` rend ses règles. Quand le plan cite des playbooks, `get_playbook` rend chaque méthode à suivre.
3. `run_checks` rend les résultats des contrôles déterministes de l'agent. L'assistant lit ensuite les fichiers et ajoute ses propres résultats, marqués `source: "assistant"`. Pour une dépendance vulnérable (DEP-001), il appelle [`check_reachability`](tools.md#check_reachability) avant de baisser la gravité.
4. `synthesize_report` fusionne tous les résultats en un seul rapport noté. L'assistant donne le score et les principaux résultats. L'agent `qa_synthesis` passe en dernier.

## Exemple

L'exemple utilise un petit dépôt git avec un seul fichier modifié, `src/app.py`, qui contient une clé d'accès AWS en clair, hache les mots de passe en MD5 et construit une requête SQL par concaténation. Les résultats viennent du serveur lancé sur ce dépôt, raccourcis pour la lecture. Aetheris répond en anglais ; votre assistant écrit la revue dans votre langue.

### 1. Planifier la revue

```json
{"tool": "plan_review", "arguments": {}}
```

La portée par défaut est `diff` : les fichiers changés par rapport à `HEAD` et les fichiers non suivis.

```json
{
  "scope": "diff",
  "base": "HEAD",
  "files": ["src/app.py"],
  "file_count": 1,
  "truncated": false,
  "max_files": 500,
  "languages": {"python": 1},
  "agents": [
    {
      "id": "security",
      "reason": "secrets and unsafe code patterns apply to any code",
      "playbooks": [
        {"id": "differential-review", "task": "analyze", "reason": "the scope is a diff"}
      ]
    },
    {"id": "architecture", "reason": "several code files may import each other", "playbooks": []},
    "... code_quality, metrics ...",
    {"id": "type_safety", "reason": "typed languages detected: python", "playbooks": []},
    "... performance, data_privacy ...",
    {
      "id": "qa_synthesis",
      "reason": "merges all findings into one report",
      "playbooks": [
        {"id": "fp-check", "task": "triage", "reason": "verify suspected security findings before reporting them"},
        {"id": "vulnerability-triage-brocards", "task": "triage", "reason": "triage reported vulnerabilities and CVEs"}
      ]
    }
  ],
  "next_steps": "For each agent listed: 1) call get_rules(agent) ..."
}
```

Le résultat contient aussi `root` (le dossier du projet) et le texte complet de `next_steps`.

### 2. Lire les règles et le playbook

```json
{"tool": "get_rules", "arguments": {"agent": "security", "language": "python"}}
```

Le résultat contient `name` et `summary` de l'agent, les 27 règles (`rules`) qui valent pour Python, les `playbooks` de l'agent, et le `finding_schema` que l'assistant doit suivre. La première règle :

```json
{
  "id": "SEC-001",
  "title": "SQL injection",
  "severity": "critical",
  "check": "Look for SQL text built by concatenation, f-strings, ...",
  "references": ["CWE-89", "OWASP A03:2021", "OWASP A05:2025"]
}
```

Le plan cite `differential-review` pour ce diff, donc l'assistant appelle aussi :

```json
{"tool": "get_playbook", "arguments": {"id": "differential-review"}}
```

Le résultat contient `steps` (la méthode), `agents`, `task` et un bloc `attribution` avec le titre, l'auteur, la source, la licence et les modifications. Voir [Playbooks](playbooks.md).

### 3. Lancer les contrôles

```json
{"tool": "run_checks", "arguments": {"agent": "security", "paths": ["src/app.py"]}}
```

```json
{
  "agent": "security",
  "checks": ["secret_scan", "security_patterns", "hidden_git_repository"],
  "checked_files": 1,
  "findings": [
    {
      "agent": "security", "rule_id": "SEC-005", "severity": "critical",
      "file": "src/app.py", "line": 4,
      "message": "secret_scan: possible aws access key",
      "evidence": "AWS_KEY = \"AKIA********2B\"", "source": "check"
    },
    {
      "agent": "security", "rule_id": "SEC-001", "severity": "high",
      "file": "src/app.py", "line": 13,
      "message": "sql_injection: SQL built by concatenation or formatting; use parameterized queries",
      "evidence": "return db.execute(\"SELECT * FROM users WHERE name = '\" + name + \"'\")",
      "source": "check"
    },
    {
      "agent": "security", "rule_id": "SEC-006", "severity": "medium",
      "file": "src/app.py", "line": 9,
      "message": "weak_crypto: weak hash or cipher; use SHA-256 or AES-256",
      "evidence": "return hashlib.md5(password.encode()).hexdigest()", "source": "check"
    }
  ],
  "finding_count": 3,
  "errors": [],
  "truncated": false
}
```

Le secret est masqué. L'assistant relit maintenant `src/app.py` avec les règles. Supposons qu'il remarque aussi que `login` écrit le courriel d'un utilisateur dans les journaux. Il l'ajoute comme un résultat à lui, sans `rule_id`, qui ne sert que si une règle s'applique :

```json
{"agent": "security", "severity": "high", "file": "src/app.py", "line": 8,
 "message": "Login logs a user email", "source": "assistant"}
```

Il répète les étapes 2 et 3 pour chaque agent du plan.

### 4. Synthétiser

```json
{"tool": "synthesize_report", "arguments": {"findings": ["...the three check findings and the assistant finding..."]}}
```

```json
{
  "total": 4,
  "duplicates_removed": 0,
  "score": 66,
  "by_severity": {"critical": 1, "high": 2, "medium": 1},
  "by_agent": {"security": 4},
  "top_findings": ["... the four findings, most severe first ..."]
}
```

Le score est de 100, moins 15 pour le résultat critical, 8 pour chaque high et 3 pour le medium : 100 - 15 - 16 - 3 = 66. L'assistant vous donne le score et les principaux résultats.
