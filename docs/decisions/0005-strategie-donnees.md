# ADR-0005 : Stratégie de données, jeux publics réels et jeu synthétique

- **Statut :** accepté
- **Date :** 2026-11-23
- **Décideur :** Ouhadi Chaimae

## Contexte

Évaluer OmniAudit AI demande des documents avec une vérité terrain : valeurs attendues des champs, positions dans la page, clauses pertinentes, anomalies présentes. Deux besoins s'opposent :

- **Réalisme** : un système évalué uniquement sur des documents qu'il a lui-même générés risque de surestimer ses performances (mises en page trop régulières, texte trop propre, absence de bruit réel).
- **Complétude** : le rapprochement à trois voies exige des dossiers cohérents facture + PO + GRN + contrat avec des anomalies connues. Aucun jeu public ne fournit de PO ni de GRN réels, et les documents d'entreprise réels sont confidentiels.

## Options étudiées

| Option | Avantages | Inconvénients |
|---|---|---|
| Synthétique seul | Vérité terrain complète, anomalies contrôlées, reproductible | Réalisme insuffisant ; résultats peu crédibles hors du générateur |
| Réel seul (jeux publics) | Documents authentiques, résultats comparables à la littérature | Pas de PO/GRN ni d'anomalies étiquetées : rapprochement non évaluable ; surtout en anglais |
| **Hybride : jeux publics réels + synthétique** | Chaque brique est évaluée sur des données réelles quand elles existent ; le synthétique couvre le rapprochement et le français | Plus de travail de conversion ; licences à respecter |

## Décision

Option hybride :

- **Jeux publics réels**, chacun affecté à la brique qu'il permet de mesurer :
  - DocILE : factures, champs et lignes ;
  - SROIE : reçus numérisés, OCR et champs clés ;
  - CORD v2 : lignes d'articles ;
  - FUNSD : OCR sur formulaires bruités ;
  - RVL-CDIP, classe « invoice » : robustesse et classification ;
  - CUAD : recherche de clauses.
- **Générateur synthétique** pour les dossiers complets avec anomalies étiquetées, les factures en français et les scans dégradés contrôlés.
- Les résultats sont **toujours rapportés par source et par langue**, jamais moyennés entre sources.

Règles de traitement :

1. Un registre versionné décrit chaque jeu : source, version, licence, empreinte SHA-256, usage autorisé.
2. Le téléchargement passe par une commande unique qui vérifie l'empreinte. Les données brutes restent dans `data/raw/`, exclu du dépôt ; aucune donnée tierce n'est redistribuée.
3. Un adaptateur par jeu convertit les annotations vers le schéma partagé. La correspondance des champs est documentée ; un champ sans équivalent est marqué absent, jamais inventé.
4. Les partitions officielles sont conservées ; sinon, un découpage développement / test fixé par graine est enregistré. Le jeu de test ne sert jamais à régler des seuils.

## Conséquences

- M1 prend en charge le registre, les adaptateurs DocILE, SROIE, CORD, FUNSD et RVL-CDIP, ainsi que l'OCR sur scans réels. M2 prend en charge CUAD.
- Les expériences E1, E2 et E5 comportent une colonne par source (section 8.3 du cahier des charges).
- L'accès à DocILE se demande dès le Sprint 0 ; SROIE, CORD et FUNSD servent de repli.
- Limite documentée : les jeux réels sont surtout en anglais ; le français réel n'est représenté que par le synthétique.
