# ADR-0001 : PO et GRN importés en données structurées

- **Statut :** proposé (à valider en Sprint 0)
- **Date :** 2026-11-23
- **Décideurs :** équipe OmniAudit AI (ingénieurs 1, 2, 3)

## Contexte

Un dossier d'audit réunit quatre documents : facture, bon de commande (PO), bon de réception (GRN) et contrat. Deux options existent pour les PO et GRN : les extraire de PDF, comme les factures, ou les importer sous forme de données structurées. Extraire trois types de documents PDF triplerait le travail d'annotation, d'évaluation et de robustesse, dans un projet de 12 semaines à trois ingénieurs.

## Décision

- **Factures** et **contrats** : PDF (natif ou numérisé).
- **PO** et **GRN** : import JSON ou CSV, validé par le même schéma que les données extraites, avec `evidence.source = "structured_import"`.
- L'extraction de PO/GRN depuis un PDF est classée **Could have** et réutilisera le pipeline des factures si le temps le permet.

## Justification

1. **Réalisme métier.** En entreprise, PO et GRN sont créés dans l'ERP ; seule la facture vient du fournisseur sous forme de document. C'est le scénario des solutions d'automatisation des comptes fournisseurs du marché.
2. **Réduction du risque.** L'effort d'extraction se concentre sur un seul type de document variable (la facture), qu'on peut donc rendre vraiment robuste et bien évaluer.
3. **Évaluation plus propre.** Les écarts détectés viennent de la facture ou des règles, pas d'une erreur d'extraction du PO ou du GRN.
4. **Aucune perte de généralité.** Le schéma commun permet d'ajouter plus tard l'extraction PDF de PO/GRN sans modifier les modules en aval.

## Conséquences

- L'ingénieur 1 livre un **importeur JSON/CSV** avec messages d'erreur ligne par ligne, en plus de l'extraction des factures.
- La classification de documents se réduit à facture / contrat / autre ; elle devient « Should have ».
- Le générateur de données produit les PO/GRN directement en JSON et les factures en PDF, à partir d'une même vérité terrain.
