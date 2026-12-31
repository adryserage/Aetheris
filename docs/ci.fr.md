---
title: "Contrôles de revue de code en CI, sans IA"
description: "Lancez les contrôles d'Aetheris dans GitHub Actions sans assistant ni clé d'API, en texte ou en fichier SARIF pour GitHub Code Scanning."
---

# Contrôles en CI

`aetheris check` lance les contrôles d'Aetheris sans assistant, par exemple dans GitHub Actions. Ce sont les mêmes que ceux de l'outil [`run_checks`](tools.md#run_checks), et ils ne demandent ni IA ni clé d'API.

Seuls les 17 contrôles listés dans [Agents](agents.md) sont lancés. Les [règles](rules/index.md) sont écrites pour un assistant qui lit le code : cette commande ne les juge pas. Un rapport vide ne veut donc pas dire qu'une revue ne trouverait rien.

```bash
uvx --from adryserage-aetheris aetheris check
```

## Options

| Option | Effet |
| --- | --- |
| `paths` | Fichiers ou dossiers du projet à contrôler. Par défaut, tout le projet, sans les fichiers exclus par `.gitignore` ou d'office (voir [`plan_review`](tools.md#plan_review)) |
| `--base <révision>` | Ne contrôler que les fichiers changés depuis cette révision git, comme `origin/main...HEAD`. Pour les dépendances, seulement les paquets ajoutés ou changés. Pas avec `paths` |
| `--agents <ids>` | Agents à lancer, séparés par des virgules, comme `security,dependency`. Par défaut, tous ceux qui ont des contrôles |
| `--format` | `text` (par défaut), un résultat par ligne, ou `sarif`, pour [SARIF 2.1.0](https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html) |
| `--output <fichier>` | Écrire le rapport dans ce fichier au lieu de la sortie standard |
| `--min-severity` | Laisser de côté les résultats sous `critical`, `high`, `medium`, `low` ou `info`. La valeur par défaut, `info`, les garde tous |
| `--fail-on` | Sortir avec le code 1 quand un résultat atteint cette gravité ou la dépasse, même si `--min-severity` l'a laissé de côté. Sans cette option, la commande ne fait que signaler |

Le projet est le dossier courant, ou `AETHERIS_ROOT`. Les secrets sont masqués dans les deux formats. L'agent `dependency` appelle les mêmes services que dans une revue : voir [Sécurité](security.md).

## Code de sortie

| Code | Sens |
| --- | --- |
| 0 | Les contrôles ont tourné, et aucun résultat n'atteint `--fail-on` |
| 1 | Un résultat atteint `--fail-on` |
| 2 | Un contrôle n'a pas pu faire son travail, et son silence ne prouve rien : il a planté, OSV, Packagist, deps.dev, npm ou PyPI n'ont pas répondu pour certains paquets, `aetheris.toml` n'a pas pu être lu, ou une limite a été atteinte : 50 000 fichiers, 200 paquets peu connus cherchés dans npm et PyPI, 10 000 paquets dans OSV, 5 000 dans deps.dev. Aussi une option fausse, une révision inconnue ou un chemin qui n'existe pas |

Ce qui n'a pas été contrôlé est écrit sur la sortie d'erreur, et dans les notifications du fichier SARIF. OpenSSF Scorecard, les scores EPSS et les catalogues de vulnérabilités exploitées ne font que compléter les résultats : quand ils ne répondent pas, la commande donne un avertissement et le code de sortie reste le même. C'est aussi le cas d'un paquet laissé de côté parce qu'il peut venir d'un registre privé.

## GitHub Code Scanning

Ce workflow affiche les résultats dans l'onglet Security du dépôt et dans les pull requests :

```yaml
name: Aetheris

on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read

jobs:
  check:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      security-events: write
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: '3.15'
      - run: pip install adryserage-aetheris
      - run: aetheris check --format sarif --output aetheris.sarif --min-severity low
      - uses: github/codeql-action/upload-sarif@v4
        if: always()
        with:
          sarif_file: aetheris.sarif
          category: aetheris
```

- Code Scanning est gratuit pour les dépôts publics. Un dépôt privé demande GitHub Code Security.
- `--min-severity low` laisse de côté les résultats `info`, comme la taille de chaque fichier.
- `critical` et `high` deviennent des erreurs, `medium` un avertissement, `low` et `info` des notes.
- Envoyez tout le projet, pas `--base` : GitHub ferme les alertes qu'un nouveau rapport ne contient plus.
- Dans une pull request, une nouvelle alerte ouvre une conversation à sa ligne. Si vos règles demandent de résoudre les conversations avant une fusion, elle bloque la fusion jusqu'à ce que quelqu'un la résolve. Pour l'éviter, retirez `pull_request:` du workflow.
- Chaque résultat a une empreinte : une alerte reste la même quand sa ligne se déplace.
- GitHub accepte 25 000 résultats par rapport et en affiche 5 000. Au-delà de 25 000, les plus graves sont gardés et le rapport le dit.

Pour bloquer une pull request, ajoutez une étape qui ne regarde que ses changements. Elle a besoin de l'historique : donnez `fetch-depth: 0` à `actions/checkout`.

```yaml
      - if: github.event_name == 'pull_request'
        env:
          BASE: ${{ github.event.pull_request.base.sha }}
        run: aetheris check --base "$BASE...HEAD" --fail-on high
```
