# Guide de contribution

## Branches

- `main` est toujours stable et démontrable. On n'y pousse jamais directement.
- Une branche par tâche, courte durée de vie :

| Préfixe | Usage | Exemple |
|---|---|---|
| `feat/` | Nouvelle fonctionnalité | `feat/invoice-extraction` |
| `fix/` | Correction | `fix/vat-rounding` |
| `docs/` | Documentation | `docs/adr-llm-choice` |
| `refactor/` | Restructuration sans changement de comportement | `refactor/matching-engine` |
| `test/` | Tests ou évaluation | `test/retrieval-benchmark` |
| `chore/` | Outillage, configuration, dépendances | `chore/docker-compose` |

## Messages de commit

Format [Conventional Commits](https://www.conventionalcommits.org/fr/) :

```
<type>(<module>): <résumé à l'impératif>
```

Types : `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `perf`.
Modules : `extraction`, `rag`, `audit`, `workflow`, `api`, `ui`, `infra`, `eval`.

Exemples :

```
feat(extraction): ancrer chaque champ extrait à sa bbox
fix(audit): appliquer la tolérance relative sur le prix unitaire
docs(adr): ajouter ADR-0002 sur le choix du LLM
```

## Pull requests

1. Ouvrir la PR vers `main` en remplissant le modèle.
2. La contribution a été **relue** par rapport à sa fiche de tâche et au cahier des charges, et les remarques ont été traitées.
3. Les tests et la CI doivent passer.
4. Toute modification d'un **schéma partagé** (`docs/specifications/`) fait l'objet d'une PR dédiée, vérifie l'impact sur les trois modules et incrémente `schema_version`.
5. Fusion en *squash merge*, puis suppression de la branche.

## Définition de « terminé »

Une tâche est terminée quand elle :

- fonctionne sur des exemples représentatifs ;
- est couverte par des tests ;
- gère proprement les entrées manquantes ou ambiguës ;
- renvoie ses preuves (page, zone, clause) quand c'est applicable ;
- est documentée si elle change une interface.

## Décisions techniques

Tout choix structurant (modèle, bibliothèque, format) fait l'objet d'une fiche ADR dans `docs/decisions/`, à partir de [`template.md`](docs/decisions/template.md), numérotée à la suite.

## Données

- **Ne jamais versionner de documents réels** (factures, contrats) ni de données personnelles.
- Seules les données synthétiques produites par le générateur sont versionnées.
- Les secrets vont dans `.env` (non versionné) ; `.env.example` documente les variables attendues.
