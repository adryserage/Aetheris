---
title: "Playbooks de revue de code pour assistants IA"
description: "Des méthodes de revue que votre assistant suit étape par étape, comme la revue différentielle ou l'analyse de variantes, adaptées des Trail of Bits Skills."
---

# Playbooks

Un playbook est une méthode de revue que votre assistant suit étape par étape, comme la revue différentielle d'un diff. Aetheris en a 7. Ils sont adaptés des [Trail of Bits Skills](https://github.com/trailofbits/skills) et servis par l'outil `get_playbook`, en anglais.

`get_rules` donne les playbooks d'un agent. `plan_review` donne ceux qui conviennent à la revue en cours. L'assistant appelle ensuite `get_playbook` avec l'identifiant et lit les étapes avant de juger le code.

| Id | Titre | Tâche | Agents | Quand l'utiliser |
| --- | --- | --- | --- | --- |
| `differential-review` | Revue de sécurité différentielle | analyze | `security` | Relire une PR, un commit ou un diff à la recherche de vulnérabilités, ou vérifier qu'un changement ne ramène pas un bogue corrigé |
| `agentic-actions-auditor` | Audit des actions pilotées par IA | analyze | `security` | Des fichiers de workflow GitHub Actions de `.github/workflows/` sont à relire et peuvent lancer des agents de code IA |
| `insecure-defaults` | Audit des réglages par défaut dangereux | analyze | `security`, `data_privacy` | Chercher dans un fichier, un dossier ou un dépôt les réglages par défaut dangereux : secrets de secours, identifiants par défaut, options qui laissent passer en cas d'erreur, cryptographie faible, accès trop larges, fuites de débogage |
| `sharp-edges` | Analyse des pièges d'une API | analyze | `security`, `api_contract` | Relire la conception d'une API, un schéma de configuration ou l'ergonomie d'une bibliothèque de cryptographie, à la recherche d'usages piégeux et de configurations dangereuses |
| `fp-check` | Vérification des faux positifs | triage | `qa_synthesis`, `security` | Vérifier si un problème de sécurité soupçonné est réel, exploitable ou un faux positif, avant de le signaler |
| `variant-analysis` | Recherche de variantes | triage | `security` | Juste après la confirmation d'un bogue ou d'un mauvais motif dans un fichier, pour trouver les autres endroits qui ont la même cause |
| `vulnerability-triage-brocards` | Tri des vulnérabilités par adages | triage | `qa_synthesis`, `dependency` | Décider si un rapport de vulnérabilité, une CVE, un avis ou un résultat automatique brut mérite une enquête |

La tâche est `analyze` pour une méthode qui cherche des problèmes, et `triage` pour une méthode qui juge des résultats déjà trouvés.

## Attribution

Les playbooks sont adaptés des [Trail of Bits Skills](https://github.com/trailofbits/skills) et restent sous [licence Creative Commons Attribution - Partage dans les mêmes conditions 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.fr) (CC BY-SA 4.0). Le reste d'Aetheris est sous licence Apache 2.0.

Chaque playbook nomme son auteur, sa source et ce qui a été modifié. `get_playbook` rend les mêmes informations dans le bloc `attribution`, que toute reproduction d'un playbook doit garder. Les sources ci-dessous sont figées au commit d'où vient l'adaptation.

| Playbook | Auteur | Source |
| --- | --- | --- |
| `differential-review` | Omar Inuwa | [SKILL.md](https://github.com/trailofbits/skills/blob/e4dd0bb5b15535f7c5a0834187dffba6ac37e4ff/plugins/differential-review/skills/differential-review/SKILL.md) |
| `agentic-actions-auditor` | Emilio López, Will Vandevanter | [SKILL.md](https://github.com/trailofbits/skills/blob/e4dd0bb5b15535f7c5a0834187dffba6ac37e4ff/plugins/agentic-actions-auditor/skills/agentic-actions-auditor/SKILL.md) |
| `insecure-defaults` | Trail of Bits | [README.md](https://github.com/trailofbits/skills/blob/e4dd0bb5b15535f7c5a0834187dffba6ac37e4ff/plugins/insecure-defaults/README.md) |
| `sharp-edges` | Trail of Bits | [SKILL.md](https://github.com/trailofbits/skills/blob/e4dd0bb5b15535f7c5a0834187dffba6ac37e4ff/plugins/sharp-edges/skills/sharp-edges/SKILL.md) |
| `fp-check` | Maciej Domanski | [SKILL.md](https://github.com/trailofbits/skills/blob/e4dd0bb5b15535f7c5a0834187dffba6ac37e4ff/plugins/fp-check/skills/fp-check/SKILL.md) |
| `variant-analysis` | Axel Mierczuk | [SKILL.md](https://github.com/trailofbits/skills/blob/e4dd0bb5b15535f7c5a0834187dffba6ac37e4ff/plugins/variant-analysis/skills/variant-analysis/SKILL.md) |
| `vulnerability-triage-brocards` | Alexis Challande, adapté de William Woodruff | [SKILL.md](https://github.com/trailofbits/skills/blob/e4dd0bb5b15535f7c5a0834187dffba6ac37e4ff/plugins/vulnerability-triage-brocards/skills/vulnerability-triage-brocards/SKILL.md) |

Les fichiers adaptés sont dans [`aetheris/playbooks/trailofbits/`](https://github.com/adryserage/aetheris/tree/main/aetheris/playbooks/trailofbits), à côté du texte de la licence. Le champ `changes` de chaque fichier dit ce qui a été condensé ou retiré.
