# OmniAudit AI

**Plateforme locale d'audit des factures fournisseurs, assistée par des agents IA.**

OmniAudit AI contrôle les factures fournisseurs avant paiement. La plateforme extrait les données des factures PDF, les rapproche des bons de commande et des bons de réception (rapprochement à trois voies), recherche les clauses contractuelles qui peuvent justifier un écart, puis produit un rapport d'audit sourcé, soumis à validation humaine.

Tout fonctionne **en local**, sans API cloud ni licence payante, sur un poste équipé d'un GPU de 4 Go.

> **Principe directeur.** L'IA lit, retrouve et explique. Le code calcule et attribue les statuts. L'humain décide. Aucun paiement ni rejet n'est exécuté automatiquement.

---

## Fonctionnalités

- **Extraction de factures** : PDF natifs et numérisés (OCR), champs typés, chaque valeur ancrée à sa position dans le document.
- **Rapprochement à trois voies** : appariement des lignes facture ↔ commande ↔ réception, calculs exacts en `Decimal`, tolérances configurables, réceptions partielles.
- **Analyse contractuelle** : recherche hybride (sémantique + plein texte) des clauses de prix, remises, révisions et frais, avec citations vérifiées mot pour mot.
- **Rapport d'audit explicable** : écarts, règle appliquée, sévérité, preuves, réserves.
- **Revue humaine** : visualisation du PDF avec surlignage des sources, correction des champs, décision tracée.
- **Confidentialité** : exécution hors ligne, masquage des données personnelles avant tout traitement par le modèle de langage.

## Architecture

```
React + PDF.js ─► FastAPI ─► Celery / Redis ─► Extraction (PyMuPDF, OCR)
                                             ─► Rapprochement (règles déterministes)
                                             ─► RAG contrats (pgvector + plein texte)
                                             ─► Agents LLM locaux (Ollama, LangGraph)
                                  PostgreSQL + pgvector · MinIO
```

| Couche | Technologies |
|---|---|
| Interface | React, TypeScript, Tailwind, PDF.js |
| API | FastAPI, Pydantic v2 |
| Traitements | Celery, Redis |
| Documents | PyMuPDF, PaddleOCR / Docling |
| IA | Ollama (LLM 3–4 B quantifié), LangGraph, FastEmbed (multilingue) |
| Données | PostgreSQL, pgvector, MinIO |
| Confidentialité | Presidio, spaCy |
| Déploiement | Docker Compose |

## Documentation

| Document | Description |
|---|---|
| [Cahier des charges](docs/cahier_des_charges.md) ([PDF](docs/cahier_des_charges.pdf)) | Périmètre, règles métier, architecture, organisation, plan de réalisation, évaluation |
| [Spécification des champs](docs/specifications/champs_documents.md) | Schémas JSON des factures, bons de commande et bons de réception |
| [Décisions d'architecture](docs/decisions/) | Fiches ADR justifiant les choix techniques |
| [Guide de contribution](CONTRIBUTING.md) | Branches, commits, revues de code |

## Structure du dépôt

```
.
├── docs/
│   ├── cahier_des_charges.md / .pdf
│   ├── specifications/        # Schémas de données partagés
│   └── decisions/             # Architecture Decision Records
├── .github/                   # Modèles d'issues et de pull requests
├── CONTRIBUTING.md
└── README.md
```

Les répertoires de code (`backend/`, `frontend/`, `workers/`, `evaluation/`) sont ajoutés au fil des sprints.

## Feuille de route

| Sprint | Semaines | Objectif |
|---|---|---|
| Sprint 0 | W1–W2 | Fondations : environnement Docker, schémas partagés, décisions techniques |
| Sprint 1 | W3–W4 | Briques de base : import, extraction native, indexation des contrats, moteur de règles |
| Sprint 2 | W5–W6 | **Tranche verticale** : un dossier traité de bout en bout dans l'interface |
| Sprint 3 | W7–W8 | Robustesse : OCR, appariement avancé, recherche hybride, premiers résultats |
| Sprint 4 | W9–W10 | Revue humaine, sécurité, masquage des données personnelles |
| Sprint 5 | W11–W12 | Évaluation complète, recette, documentation, démonstration |

## Modules

| Module | Responsabilités |
|---|---|
| M1 : Document Intelligence | Import, extraction PDF/OCR, ancrage des champs, masquage des données personnelles, visualiseur PDF |
| M2 : Contrats et LLM | RAG contractuel, recherche hybride, analyse des clauses, banc d'essai des modèles, sécurité des prompts |
| M3 : Audit et orchestration | Rapprochement, règles et sévérité, workflow des agents, rapport, revue humaine, journal |

## Auteure

Ouhadi Chaimae, élève ingénieure en intelligence artificielle.

## Statut

Projet en phase de cadrage (Sprint 0).
