# OmniAudit AI : Spécification des champs (Facture, PO, GRN)

Version 1.0 (à valider avec les ingénieurs 2 et 3 lors de la réunion de schémas).
Responsable : Ingénieur 1 (Document Intelligence).

> **Sources.** Les factures sont extraites de PDF. Les PO et GRN sont **importés en JSON/CSV** (voir ADR-0001). Ils utilisent la même structure (`ExtractedField`) pour que les modules en aval traitent toutes les sources de la même façon, avec `evidence.source = "structured_import"`, `confidence = 1.00` et `evidence.locator` qui indique la ligne CSV ou le chemin JSON d'origine.

---

## 1. Conventions communes

| Sujet | Règle |
|---|---|
| Format de fichier | JSON UTF-8 |
| Noms de champs | `snake_case`, en anglais |
| Dates | Chaîne ISO 8601 `YYYY-MM-DD` (ex. `2026-11-03`) |
| Montants et quantités | **Chaîne décimale** avec point (ex. `"1250.50"`). Jamais de `float`. Séparateurs de milliers supprimés. En Python : `Decimal` |
| Devise | Code ISO 4217 en majuscules (`MAD`, `EUR`, `USD`) |
| Taux (TVA, remise) | Chaîne décimale en pourcentage (ex. `"20.00"` pour 20 %) |
| Unité de mesure | Code normalisé en majuscules : `PCE` (pièce), `KG`, `L`, `M`, `BOX`, `PAL`, `H`, `OTHER` |
| Pays | Code ISO 3166-1 alpha-2 (`MA`, `FR`) |
| Texte | Espaces superflus supprimés, casse d'origine conservée |
| Champ absent du document | `value: null` et `status: "missing"` (ne jamais inventer) |
| IDs internes | UUID v4 en chaîne |

### 1.1 Structure d'un champ extrait (`ExtractedField`)

Tous les champs métier ci-dessous sont enveloppés dans cette structure.

| Clé | Type | Obligatoire | Description |
|---|---|---|---|
| `value` | type du champ ou `null` | oui | Valeur normalisée |
| `raw_text` | string ou `null` | oui | Texte brut tel que lu dans le document |
| `confidence` | decimal 0 à 1 | oui | Confiance de l'extraction (`0.00` si absent) |
| `status` | enum | oui | `ok`, `uncertain`, `missing`, `invalid` |
| `evidence` | objet ou `null` | oui | Voir 1.2 |

Règle : `status = "uncertain"` si `confidence < 0.80`. `status = "invalid"` si la valeur échoue à une règle de validation (section 6).

### 1.2 Preuve (`Evidence`)

| Clé | Type | Description |
|---|---|---|
| `document_id` | UUID | Document source |
| `page` | integer ≥ 1 ou `null` | Numéro de page (commence à 1). `null` pour un import structuré |
| `bbox` | array de 4 nombres ou `null` | `[x0, y0, x1, y1]` en points PDF, origine en haut à gauche de la page |
| `source` | enum | `native_text`, `ocr` ou `structured_import` |
| `locator` | string ou `null` | Pour un import structuré : ligne CSV (`"line:12"`) ou chemin JSON (`"$.line_items[0].quantity"`) |

Règle d'ancrage (PDF uniquement) : le `raw_text` d'un champ doit être retrouvé parmi les mots de la page indiquée, et la `bbox` en est déduite. Si le texte n'est pas retrouvé, la confiance est abaissée et `status = "uncertain"`.

---

## 2. Enveloppe du document (`ExtractedDocument`)

| Champ | Type | Format / valeurs | Obligatoire | Remarque |
|---|---|---|---|---|
| `schema_version` | string | `"1.0"` | oui | |
| `document_id` | UUID | UUID v4 | oui | |
| `case_id` | UUID | UUID v4 | oui | Identifiant du dossier |
| `document_type` | enum | `invoice`, `purchase_order`, `goods_received_note`, `contract`, `unknown` | oui | Résultat de la classification |
| `type_confidence` | decimal | 0 à 1 | oui | |
| `file_name` | string | | oui | |
| `file_sha256` | string | 64 caractères hexadécimaux | oui | Détection de doublons |
| `page_count` | integer | ≥ 1 | oui | |
| `pdf_kind` | enum | `native`, `scanned`, `mixed` | oui | |
| `language` | string | `fr`, `en`, `ar`, `mixed` | oui | |
| `processed_at` | string | ISO 8601 date-heure UTC (`2026-11-23T10:15:00Z`) | oui | |
| `pipeline_version` | string | ex. `"ocr-0.1.0"` | oui | Traçabilité |
| `data` | objet | `Invoice`, `PurchaseOrder` ou `GoodsReceivedNote` | oui | Selon `document_type` |
| `warnings` | array de string | | oui | Peut être vide |
| `errors` | array d'objets `{code, message}` | | oui | Peut être vide |

---

## 3. Types réutilisables

### 3.1 `Party` (fournisseur ou client)

| Champ | Type | Format | Obligatoire |
|---|---|---|---|
| `name` | ExtractedField(string) | texte | oui |
| `normalized_name` | string | minuscules, sans ponctuation ni forme juridique (SARL, SA, Ltd) | oui (calculé) |
| `tax_id` | ExtractedField(string) | ICE (Maroc, 15 chiffres), IF, TVA intracom. (ex. `FR12345678901`) | non |
| `address` | ExtractedField(string) | texte libre | non |
| `country` | ExtractedField(string) | ISO 3166-1 alpha-2 | non |
| `iban` | ExtractedField(string) | IBAN sans espaces, majuscules | non |

### 3.2 `LineItem` (ligne d'article)

| Champ | Type | Format | Obligatoire | Remarque |
|---|---|---|---|---|
| `line_number` | integer | ≥ 1 | oui | Ordre dans le document |
| `item_reference` | ExtractedField(string) | code article / SKU, majuscules, sans espaces autour | oui | Clé de rapprochement |
| `description` | ExtractedField(string) | texte | oui | |
| `quantity` | ExtractedField(decimal) | `"10.000"`, ≥ 0 | oui | |
| `unit` | ExtractedField(string) | code normalisé (section 1) | oui | |
| `unit_price` | ExtractedField(decimal) | `"125.5000"`, ≥ 0, hors taxe | oui (facture, PO) | Absent du GRN |
| `discount_rate` | ExtractedField(decimal) | pourcentage `"5.00"`, 0 à 100 | non | |
| `discount_amount` | ExtractedField(decimal) | montant `"12.50"` | non | |
| `tax_rate` | ExtractedField(decimal) | pourcentage `"20.00"` | non | |
| `line_total` | ExtractedField(decimal) | `"1255.00"`, total HT de la ligne | oui (facture, PO) | |

### 3.3 `Totals`

| Champ | Type | Format | Obligatoire |
|---|---|---|---|
| `subtotal` | ExtractedField(decimal) | total HT avant remise globale | oui |
| `global_discount` | ExtractedField(decimal) | montant | non |
| `shipping_cost` | ExtractedField(decimal) | montant HT | non |
| `tax_total` | ExtractedField(decimal) | total des taxes | oui |
| `total_excl_tax` | ExtractedField(decimal) | total HT | oui |
| `total_incl_tax` | ExtractedField(decimal) | total TTC | oui |
| `tax_breakdown` | array de `{rate, base, amount}` | decimals en chaînes | non |

---

## 4. Facture (`Invoice`)

| Champ | Type | Format | Obligatoire | Remarque |
|---|---|---|---|---|
| `invoice_number` | ExtractedField(string) | texte, majuscules, espaces retirés | oui | Sert à détecter les doublons |
| `invoice_date` | ExtractedField(date) | `YYYY-MM-DD` | oui | |
| `due_date` | ExtractedField(date) | `YYYY-MM-DD` | non | |
| `payment_terms` | ExtractedField(string) | texte libre (ex. « 30 jours fin de mois ») | non | |
| `supplier` | Party | voir 3.1 | oui | |
| `buyer` | Party | voir 3.1 | oui | |
| `po_number` | ExtractedField(string) | texte | non (voir règle 6) | Lien vers le PO |
| `grn_number` | ExtractedField(string) | texte | non | |
| `contract_reference` | ExtractedField(string) | texte | non | |
| `currency` | ExtractedField(string) | ISO 4217 | oui | |
| `line_items` | array de LineItem | au moins 1 | oui | |
| `totals` | Totals | voir 3.3 | oui | |
| `notes` | ExtractedField(string) | texte libre | non | |

---

## 5. Bon de commande (`PurchaseOrder`)

Source : import JSON/CSV (export ERP ou saisie de démonstration). L'extraction depuis un PDF est « Could have ». Un PO peut être lié à **plusieurs GRN** (livraisons partielles).

| Champ | Type | Format | Obligatoire | Remarque |
|---|---|---|---|---|
| `po_number` | ExtractedField(string) | texte, majuscules | oui | Clé de liaison avec facture et GRN |
| `po_date` | ExtractedField(date) | `YYYY-MM-DD` | oui | |
| `supplier` | Party | voir 3.1 | oui | |
| `buyer` | Party | voir 3.1 | oui | |
| `currency` | ExtractedField(string) | ISO 4217 | oui | |
| `expected_delivery_date` | ExtractedField(date) | `YYYY-MM-DD` | non | |
| `delivery_address` | ExtractedField(string) | texte | non | |
| `payment_terms` | ExtractedField(string) | texte | non | |
| `contract_reference` | ExtractedField(string) | texte | non | |
| `line_items` | array de LineItem | au moins 1 | oui | `unit_price` et `line_total` obligatoires |
| `totals` | Totals | voir 3.3 | oui | |

### Bon de réception (`GoodsReceivedNote`)

Source : import JSON/CSV, comme le PO.

| Champ | Type | Format | Obligatoire | Remarque |
|---|---|---|---|---|
| `grn_number` | ExtractedField(string) | texte, majuscules | oui | |
| `grn_date` | ExtractedField(date) | `YYYY-MM-DD` | oui | Date de réception |
| `po_number` | ExtractedField(string) | texte | oui | Lien vers le PO |
| `supplier` | Party | voir 3.1 | oui | |
| `received_by` | ExtractedField(string) | nom | non | Donnée personnelle, à masquer avant le LLM |
| `delivery_note_number` | ExtractedField(string) | texte | non | Bon de livraison du fournisseur |
| `line_items` | array de LineItem | au moins 1 | oui | Prix et totaux absents. Quantité = **quantité reçue** |
| `line_items[].quantity_rejected` | ExtractedField(decimal) | ≥ 0 | non | Quantité refusée ou endommagée |
| `line_items[].condition` | ExtractedField(string) | `good`, `damaged`, `partial` | non | |

---

## 6. Règles de validation (calculées par le code, pas par le LLM)

| Code | Règle | Conséquence |
|---|---|---|
| V01 | Champs obligatoires présents | Sinon `status = missing` et avertissement |
| V02 | `currency` appartient à ISO 4217 | Sinon `invalid` |
| V03 | Dates valides, `due_date ≥ invoice_date` | Sinon `invalid` |
| V04 | `line_total = quantity × unit_price − remise` (tolérance 0.01) | Sinon avertissement `LINE_TOTAL_MISMATCH` |
| V05 | `somme(line_total) = subtotal` (tolérance 0.01) | Sinon avertissement `SUBTOTAL_MISMATCH` |
| V06 | `total_excl_tax + tax_total = total_incl_tax` (tolérance 0.01) | Sinon avertissement `TOTAL_MISMATCH` |
| V07 | `quantity ≥ 0` et `unit_price ≥ 0` | Sinon `invalid` |
| V08 | `unit` fait partie des codes normalisés | Sinon `OTHER` avec avertissement |
| V09 | Facture sans `po_number` | Avertissement (le rapprochement ne pourra pas conclure « conforme ») |
| V10 | Le JSON respecte le schéma Pydantic | Sinon `errors` |

Les tolérances (0.01) sont des valeurs de départ. L'ingénieur 3 définit les tolérances de rapprochement métier.

---

## 7. Exemple de facture (extrait)

```json
{
  "schema_version": "1.0",
  "document_id": "8f14e45f-ceea-4b6a-9d1c-0a1b2c3d4e5f",
  "case_id": "c0a80101-0000-4000-8000-000000000001",
  "document_type": "invoice",
  "type_confidence": 0.97,
  "file_name": "facture_FA-2026-0412.pdf",
  "file_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "page_count": 1,
  "pdf_kind": "native",
  "language": "fr",
  "processed_at": "2026-11-23T10:15:00Z",
  "pipeline_version": "extract-0.1.0",
  "data": {
    "invoice_number": {
      "value": "FA-2026-0412", "raw_text": "N° FA-2026-0412",
      "confidence": 0.99, "status": "ok",
      "evidence": {"document_id": "8f14e45f-ceea-4b6a-9d1c-0a1b2c3d4e5f", "page": 1, "bbox": [412.0, 60.5, 540.2, 74.0], "source": "native_text"}
    },
    "invoice_date": {
      "value": "2026-11-03", "raw_text": "03/11/2026",
      "confidence": 0.98, "status": "ok",
      "evidence": {"document_id": "8f14e45f-ceea-4b6a-9d1c-0a1b2c3d4e5f", "page": 1, "bbox": [412.0, 78.0, 500.0, 90.0], "source": "native_text"}
    },
    "po_number": {
      "value": "PO-7781", "raw_text": "Réf. commande : PO-7781",
      "confidence": 0.95, "status": "ok", "evidence": null
    },
    "currency": {"value": "MAD", "raw_text": "MAD", "confidence": 0.99, "status": "ok", "evidence": null},
    "line_items": [
      {
        "line_number": 1,
        "item_reference": {"value": "ART-001", "raw_text": "ART-001", "confidence": 0.97, "status": "ok", "evidence": null},
        "description": {"value": "Papier A4 80g (ramette)", "raw_text": "Papier A4 80g (ramette)", "confidence": 0.96, "status": "ok", "evidence": null},
        "quantity": {"value": "100.000", "raw_text": "100", "confidence": 0.98, "status": "ok", "evidence": null},
        "unit": {"value": "PCE", "raw_text": "ramette", "confidence": 0.90, "status": "ok", "evidence": null},
        "unit_price": {"value": "32.5000", "raw_text": "32,50", "confidence": 0.98, "status": "ok", "evidence": null},
        "line_total": {"value": "3250.00", "raw_text": "3 250,00", "confidence": 0.98, "status": "ok", "evidence": null}
      }
    ],
    "totals": {
      "subtotal": {"value": "3250.00", "raw_text": "3 250,00", "confidence": 0.98, "status": "ok", "evidence": null},
      "tax_total": {"value": "650.00", "raw_text": "650,00", "confidence": 0.98, "status": "ok", "evidence": null},
      "total_excl_tax": {"value": "3250.00", "raw_text": "3 250,00", "confidence": 0.98, "status": "ok", "evidence": null},
      "total_incl_tax": {"value": "3900.00", "raw_text": "3 900,00", "confidence": 0.98, "status": "ok", "evidence": null}
    }
  },
  "warnings": [],
  "errors": []
}
```

(Dans l'exemple, `evidence: null` est utilisé par brièveté. En réel, chaque champ extrait doit avoir sa preuve.)

---

## 8. Points à valider avec l'équipe

1. Langue des documents et devises de départ.
2. Les clés `po_number` / `grn_number` suffisent-elles pour lier les documents ? (sinon : liaison par fournisseur et référence article)
3. Format de la preuve (`bbox` en points PDF) acceptable pour l'ingénieur 3 et pour l'interface de revue.
4. Tolérances de validation arithmétique (V04 à V06) à aligner avec l'ingénieur 3.
5. Gestion des **taxes par ligne** ou **globales** selon les documents réels.
6. Champs supplémentaires nécessaires à l'audit (ex. frais de transport, conditions Incoterms).
