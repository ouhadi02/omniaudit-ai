# Jeux de données publics d'évaluation

Ce document décrit les six jeux publics de documents réels retenus par l'[ADR-0005](decisions/0005-strategie-donnees.md) et la commande qui les télécharge. Il complète la section 8.1 du [cahier des charges](cahier_des_charges.md). La source de vérité technique est le registre `backend/src/omniaudit/datasets/registry.json` (version du registre : `1.0.0`). Les valeurs ci-dessous en sont la copie ; un test vérifie que les noms, licences et versions du registre figurent dans ce document.

## Règles

- **Jamais versionnés.** Les fichiers bruts sont téléchargés dans `data/raw/<jeu>/`, dossier exclu de Git. Aucune image, aucune annotation ni aucun enregistrement réel n'est commité, copié dans un test ou redistribué.
- **Registre versionné.** Chaque jeu a une source épinglée (commit, étiquette de version ou enregistrement Zenodo), une version, une licence, un usage autorisé, et une empreinte SHA-256 pour chaque fichier.
- **Empreintes observées.** Les empreintes du registre ont été calculées sur les fichiers réellement téléchargés, puis vérifiées par un second téléchargement complet.
- **Résultats par source et par langue.** Les résultats d'évaluation sont rapportés séparément pour chaque jeu et chaque langue, jamais moyennés entre sources.
- **Partitions officielles.** Elles sont conservées quand elles existent ; sinon un découpage développement / test fixé par graine est enregistré, et le jeu de test ne sert jamais à régler des seuils.
- **Langues.** Les jeux publics sont en anglais (indonésien pour CORD). Le français est couvert par le jeu synthétique.

## Utilisation

Depuis la racine du dépôt, avec l'environnement `backend/.venv` :

```powershell
backend\.venv\Scripts\python -m omniaudit.datasets list
backend\.venv\Scripts\python -m omniaudit.datasets fetch --all
backend\.venv\Scripts\python -m omniaudit.datasets fetch cuad funsd
backend\.venv\Scripts\python -m omniaudit.datasets verify --all
```

| Commande | Effet |
|---|---|
| `python -m omniaudit.datasets list` | Une ligne par jeu : nom, version, licence, accès, taille totale, état local (`absent`, `incomplet`, `présent`, `vérifié`). |
| `python -m omniaudit.datasets fetch <nom>... \| --all` | Télécharge dans `data/raw/<nom>/`, contrôle la taille et le SHA-256, puis extrait les archives dans `extracted/`. Un fichier déjà présent dont l'empreinte est correcte n'est pas retéléchargé. Un fichier local qui ne correspond pas au registre est signalé et n'est remplacé qu'avec `--force`. |
| `python -m omniaudit.datasets verify <nom>... \| --all` | Recalcule les empreintes locales et affiche `OK`, `ÉCART`, `ABSENT` (ou `NON VÉRIFIÉ` si le registre n'a pas d'empreinte) pour chaque fichier. |

Options de `fetch` : `--root DIR` (dossier des données brutes, défaut `data/raw`), `--force`, `--no-extract`, `--token-file FILE`, `--timeout SECONDES` (60 par défaut). `--all` télécharge tous les jeux en accès libre ; les jeux à jeton sans jeton et les jeux à accès manuel sont ignorés avec un message.

Codes de sortie : `0` succès ; `1` écart d'empreinte, erreur de téléchargement ou archive dangereuse ; `2` erreur d'usage (jeu inconnu, arguments invalides) ; `3` jeu demandé explicitement mais ignoré (jeton absent ou accès manuel).

Chaque dossier `data/raw/<nom>/` contient un fichier `.fetch.json` (version du registre, version du jeu, nom, empreinte et taille de chaque fichier, URL avec le jeton masqué). Les archives sont extraites en refusant les chemins absolus, les composants `..`, les liens et les fichiers spéciaux.

## Conversion vers le format commun

Chaque jeu de documents réels est converti par un adaptateur vers **un format de vérité terrain unique** (`omniaudit.datasets.groundtruth`, version `1.0`). Un document converti décrit une page : son identité et sa partition, la référence de l'image et sa taille, les mots OCR avec leurs boîtes en pixels, les champs clés rangés selon leur chemin dans le schéma `Invoice` partagé, et les lignes d'articles (vides tant que le jeu ne les annote pas). Les résultats sont écrits dans `data/processed/<jeu>/` (`manifest.json` et `documents/<id>.json`), dossier **jamais versionné**.

| Champ de `RealDocumentTruth` | Contenu |
|---|---|
| `format_version`, `dataset`, `dataset_version` | version du format (`1.0`), nom et version du jeu dans le registre |
| `doc_id` | identifiant stable du document (nom de fichier du jeu) |
| `split`, `split_origin` | `train`, `validation`, `test` ou `dev` ; `official` (partition du jeu) ou `seeded` (découpage par graine) |
| `language` | code ISO 639-1 |
| `image`, `image_width`, `image_height` | chemin de l'image relatif à `data/raw/<jeu>/` (séparateur `/`, sans `..`) et taille en pixels |
| `words` | mots OCR : `text` et `bbox` = `[x0, y0, x1, y1]` en pixels, origine en haut à gauche |
| `fields` | les douze champs clés (`invoice_number`, `invoice_date`, `due_date`, `supplier.name`, `supplier.address`, `supplier.tax_id`, `buyer.name`, `currency`, `totals.subtotal`, `totals.tax_total`, `totals.total_excl_tax`, `totals.total_incl_tax`), chacun avec `value` (forme normalisée), `raw_text` (annotation d'origine), `status` et `warning` |
| `line_items` | lignes d'articles (`description`, `quantity`, `unit_price`, `line_total`, chacun avec les mêmes statuts) |
| `warnings` | avertissements du document, en français |

Les dates sont au format `AAAA-MM-JJ`, les montants sont des chaînes décimales, les devises des codes ISO 4217. Chaque champ a l'un des quatre statuts suivants :

| Statut | Sens |
|---|---|
| `ok` | le jeu annote ce champ pour ce document et la valeur a été normalisée |
| `missing` | le jeu annote ce champ en général, mais il est absent ou vide pour ce document |
| `invalid` | une annotation existe mais ne peut pas être normalisée : `value` est nul, `raw_text` est conservé et `warning` explique la cause |
| `not_annotated` | le jeu n'annote jamais ce champ : la valeur n'est pas inventée |

Commandes (depuis la racine du dépôt) :

```powershell
backend\.venv\Scripts\python -m omniaudit.datasets convert sroie
backend\.venv\Scripts\python -m omniaudit.datasets stats sroie
backend\.venv\Scripts\python -m omniaudit.datasets stats sroie --json
backend\.venv\Scripts\python -m omniaudit.datasets convert cord_v2
backend\.venv\Scripts\python -m omniaudit.datasets stats cord_v2
```

| Commande | Effet |
|---|---|
| `convert <nom>... [--root DIR] [--out DIR]` | Convertit les jeux nommés (`sroie` et `cord_v2` ont un adaptateur ; prévus : T-D3, T-D4, T-D5) et réécrit entièrement `<out>/<nom>/` (défaut `data/processed`). Les fichiers d'une exécution précédente ne survivent pas ; deux exécutions donnent des fichiers identiques octet pour octet. |
| `stats <nom>... [--root DIR] [--out DIR] [--json]` | Lit la conversion et affiche, par partition, le nombre de documents, les documents incomplets, les mots par document (minimum, médiane, maximum), pour chaque champ clé le nombre de `ok`, `missing`, `invalid` et `not_annotated`, puis les lignes d'articles : lignes par document (minimum, médiane, maximum), total, et les quatre statuts de chacune des colonnes `description`, `quantity`, `unit_price` et `line_total` (des zéros pour un jeu sans lignes annotées, comme SROIE). `--json` donne les mêmes statistiques en un objet JSON. |

Codes de sortie : `0` succès ; `1` données absentes ou illisibles (lancer `fetch` ou `convert` d'abord) ; `2` erreur d'usage (jeu inconnu, jeu sans adaptateur). Aucune des deux commandes n'accède au réseau.

## Procédure du jeton DocILE

DocILE n'est pas librement téléchargeable : l'accès est accordé sur demande.

1. Demander l'accès sur <https://docile.rossum.ai/> (formulaire de la page du jeu). Rossum envoie un jeton personnel.
2. Enregistrer le jeton seul, sur une ligne, dans `data/private/docile_token.txt`. Ce dossier est exclu de Git.
3. Lancer `python -m omniaudit.datasets fetch docile` (ou `--token-file FICHIER` pour un autre emplacement).

Sans jeton, la commande affiche « Jeton DocILE absent : déposez-le dans data/private/docile_token.txt (voir docs/donnees.md). » et se termine avec le code 3 ; `fetch --all` ignore simplement DocILE. Le jeton n'apparaît jamais dans les messages, les journaux ni `.fetch.json`. Tant que l'accès n'est pas accordé, l'empreinte et la taille de DocILE sont inconnues : après le premier téléchargement, elles sont affichées et enregistrées dans `.fetch.json` avec la mention « empreinte non vérifiée (absente du registre) ».

## Fiches

### SROIE (ICDAR 2019), reçus numérisés

- **Nom du registre :** `sroie`
- **Contenu :** reçus numérisés avec le texte OCR et ses positions (`box/`), les champs clés (`key/` : fournisseur, adresse, date, total) et les images (`img/`).
- **Version / révision épinglée :** `27be4271b251` (commit `27be4271b251c256f695acbade9a801bffe85994`).
- **Source exacte :** miroir public GitHub `zzzDavid/ICDAR-2019-SROIE`, archive `https://codeload.github.com/zzzDavid/ICDAR-2019-SROIE/zip/27be4271b251c256f695acbade9a801bffe85994`. Le miroir corrige quelques erreurs du jeu d'origine (script `scripts/check_data.py`). Le jeu officiel est publié sur <https://rrc.cvc.uab.es/?ch=13>.
- **Licence et usage autorisé :** Usage recherche (SROIE), miroir sous MIT. Le jeu d'origine est destiné à la recherche non commerciale ; la licence MIT du miroir couvre son code, pas les reçus. Pas de redistribution.
- **Citation :** Z. Huang et al., ICDAR 2019 Competition on Scanned Receipt OCR and Information Extraction (SROIE), ICDAR 2019.
- **Langues :** anglais.
- **Partitions officielles :** 626 reçus d'entraînement dans le miroir (`data/img`, `data/box`, `data/key`). La partition de test officielle (347 reçus) n'y figure pas : un découpage développement / test fixé par graine sera enregistré par l'adaptateur.
- **Usage dans le projet :** E1 et E5, mesure de l'OCR (CER, WER) et des champs clés sur reçus numérisés (total SROIE vers `total_ttc`).
- **Taille et empreinte :** 1 fichier, 294 236 982 octets (280,6 Mio). SHA-256 : `48563eb9472b5774512aaca716d789f29ef407fb19fe47a4771e8646abb9593a`. Extraite : 1 980 fichiers.
- **Limites connues :** reçus malaisiens en anglais, un seul type de document ; pas de lignes d'articles dans les champs clés ; partition de test absente du miroir.
- **Correspondance des champs (adaptateur `sroie`, format commun) :**

| Clé SROIE | Chemin partagé | Type |
|---|---|---|
| `company` | `supplier.name` | texte |
| `address` | `supplier.address` | texte |
| `date` | `invoice_date` | date |
| `total` | `totals.total_incl_tax` | décimal |
| aucune | tous les autres champs clés (dont `currency`) | `not_annotated` |

  Une clé absente ou vide donne `missing`. Une clé inconnue du JSON est signalée dans les avertissements du document. La devise n'est pas annotée par le jeu (les reçus sont en MYR) : elle n'est pas inventée. Les mots viennent de `box/` (`x1,y1,...,x4,y4,texte`, le texte pouvant contenir des virgules) ; la boîte est l'enveloppe des quatre points, ramenée dans l'image, une boîte dégénérée étant élargie à 1 pixel. Une ligne mal formée est ignorée avec l'avertissement « ligne N ignorée : cause ».
- **Normalisation :** texte : espaces internes réduits à un seul, casse conservée. Date : `jj/mm/aaaa`, `jj/mm/aa`, `jj-mm-aaaa`, `jj-mm-aa`, `jj.mm.aaaa`, `aaaa/mm/jj`, `aaaa-mm-jj`, `aaaammjj`, `jj MMM aaaa`, `jj MMM aa`, `jj-MMM-aaaa` (mois anglais abrégés, casse libre) ; lecture jour d'abord, années à deux chiffres lues `20aa` ; une date inexistante, illisible ou multiple est `invalid`, jamais devinée. Montant : marqueurs de devise et lettres autour du nombre retirés (`RM`, `$`), virgule de milliers supprimée (`1,234.50` donne `1234.50`), virgule décimale acceptée (`9,50` donne `9.50`) ; négatif ou illisible : `invalid`.
- **Découpage :** le miroir ne contient que les 626 reçus d'entraînement. L'adaptateur trie les identifiants, les mélange avec `random.Random(20261123)` et réserve `arrondi_demi_supérieur(626 × 0,20)` = 125 reçus au test ; les 501 autres sont en développement (`dev`). Graine, ratio et listes d'identifiants sont enregistrés dans `manifest.json`. Le jeu de test ne sert jamais à régler des seuils.
- **Statistiques mesurées (626 documents, 0 incomplet, 0 avertissement) :** mots par document : minimum 18, médiane 50, maximum 153. `supplier.name` : 626 `ok`. `supplier.address` : 625 `ok`, 1 `missing`. `invoice_date` : 622 `ok`, 4 `invalid` (0,64 %, tous dans `dev`) : deux dates au format mois/jour, une date `jjmmaaaa` sans séparateur, une date de forme `MMM j, aaaa`. `totals.total_incl_tax` : 624 `ok`, 1 `missing` (valeur vide), 1 `invalid` (montant négatif). Tous les autres champs clés sont `not_annotated`.

### CORD v2, reçus photographiés

- **Nom du registre :** `cord_v2`
- **Contenu :** 1 000 reçus photographiés, avec images, lignes d'articles et totaux annotés, au format parquet (images et annotations dans le même fichier).
- **Version / révision épinglée :** `7f0115a4b758` (commit `7f0115a4b758a71d6473b8d085751692da2fef98`).
- **Source exacte :** dépôt Hugging Face `naver-clova-ix/cord-v2`, fichiers `data/*.parquet` téléchargés par `https://huggingface.co/datasets/naver-clova-ix/cord-v2/resolve/7f0115a4b758a71d6473b8d085751692da2fef98/data/<fichier>`.
- **Licence et usage autorisé :** CC BY 4.0, usage libre avec mention de la source.
- **Citation :** S. Park et al., CORD: A Consolidated Receipt Dataset for Post-OCR Parsing, Document Intelligence Workshop at NeurIPS 2019.
- **Langues :** indonésien (reçus indonésiens).
- **Partitions officielles :** entraînement (800 reçus, 4 fichiers), validation (100, 1 fichier), test (100, 1 fichier).
- **Usage dans le projet :** E1, extraction des lignes d'articles (désignation, quantité, prix, montant) et des totaux.
- **Taille et empreinte :** 6 fichiers, 2 307 284 272 octets (2,1 Gio au total).

| Fichier | Octets | SHA-256 |
|---|---|---|
| `train-00000-of-00004.parquet` | 490 224 630 | `da3994eee1bf9bd3c57f0d53a72c3a6812c8696c5ba26245987949ddf73483cc` |
| `train-00001-of-00004.parquet` | 441 418 432 | `cce4def16a0d6a6c75f80be712f7494c56c318a8829b712f5c62650155c9e58e` |
| `train-00002-of-00004.parquet` | 443 802 181 | `591e2db8fe8b1d364b054f46e8c375b7f00e72578914ba46a573b6858162cab2` |
| `train-00003-of-00004.parquet` | 455 555 434 | `1ffd9de8d6fbcee7630fd4cdfedff05b9b7fabc0fae4fc17557c5fe7cf178748` |
| `validation-00000-of-00001.parquet` | 242 080 800 | `0d0f6dac11fdcc549de2746aa9f53136a3bc22a2a1aff2b0b847f7622ad60c15` |
| `test-00000-of-00001.parquet` | 234 202 795 | `51c65f1788faff392abe2a0b55b023eb23e9be551c509138eaa3a832514224e7` |

- **Limites connues :** reçus indonésiens, monnaie IDR, mise en page de reçus de caisse ; pas de factures fournisseurs ; l'adaptateur lit les fichiers parquet avec `pyarrow`.
- **Adaptateur `cord_v2` (format commun) :** lit les six fichiers parquet de `data/raw/cord_v2/` par petits lots de 16 lignes, un fichier à la fois. Les images ne sont ni extraites ni copiées. Les mots viennent des `valid_line` : ce sont les lignes de texte annotées du reçu, pas une OCR complète de la photo.
- **Référence d'image :** `image` vaut `<fichier>.parquet#row=<numéro de ligne dans ce fichier>` (par exemple `train-00002-of-00004.parquet#row=17`). `read_cord_image(dataset_dir, image_ref)` (dans `omniaudit.datasets.adapters`) relit les octets de cette seule ligne ; une référence mal formée ou un fichier absent donne une `AdapterError` en français. La taille de l'image est lue dans son en-tête (sans décoder les pixels) ; si elle diffère de `meta.image_size`, la taille réelle est utilisée et un avertissement est ajouté au document.
- **Partitions officielles :** `train` (800), `valid` devient `validation` (100) et `test` (100). Le `doc_id` est `<partition>-<image_id sur 4 chiffres>` (`validation-0007`). Une ligne dont `meta.split` ne correspond pas au nom du fichier, ou un identifiant en double, arrête la conversion avec une erreur. Pas de graine ni de ratio : `split_origin` vaut `official`.
- **Correspondance des champs clés :**

| Clé CORD | Chemin partagé | Normalisation |
|---|---|---|
| `sub_total.subtotal_price` | `totals.subtotal` | montant en roupies |
| `sub_total.tax_price` | `totals.tax_total` | montant en roupies |
| `total.total_price` | `totals.total_incl_tax` | montant en roupies |
| aucune | tous les autres champs clés | `not_annotated` |

  Le magasin, la date et la devise ne sont pas annotés dans cette version : `supplier.name`, `invoice_date` et `currency` restent `not_annotated` (IDR est implicite, il n'est pas inventé). `totals.total_excl_tax` n'est pas déduit. Une clé ou une section absente, ou une chaîne vide, donne `missing`. Une valeur donnée sous forme de liste de textes est normalisée élément par élément : si tous sont `ok` et égaux, le champ est `ok` (`raw_text` = éléments joints par ` | `) avec un avertissement du document ; sinon il est `invalid` (« plusieurs valeurs annotées »). `sub_total` donné comme liste d'objets est lu clé par clé de la même façon (une liste d'objets où la clé n'apparaît qu'une fois reste une liste : même règle, avec l'avertissement du document). Tout autre type (objet, nombre) est `invalid`.
- **Correspondance des lignes d'articles :**

| Clé CORD (`gt_parse.menu[]`) | Colonne | Normalisation |
|---|---|---|
| `nm` | `description` | texte |
| `cnt` | `quantity` | quantité |
| `unitprice` | `unit_price` | montant en roupies |
| `price` | `line_total` | montant en roupies |

  Une ligne par élément de premier niveau de `menu` (un objet seul compte pour une ligne), `line_number` à partir de 1 dans l'ordre du fichier. Une clé absente (souvent `unitprice`) donne `missing`. Mêmes règles pour les listes et les autres types que pour les champs clés.
- **Montants en roupies (`normalize_idr_amount`) :** retire en tête `Rp`, `Rp.` ou `IDR` (casse libre), un `@` et une paire de crochets. Un séparateur `.`, `,` ou espace suivi d'exactement trois chiffres est un séparateur de milliers (`16,500` donne `16500`, `60.000` donne `60000`, `1.000.000` donne `1000000`, `1 500` donne `1500`). Le dernier séparateur suivi d'un ou deux chiffres est la virgule décimale (`9.999,99` donne `9999.99`, `99,999.99` donne `99999.99`, `1,5` donne `1.5`) ; les chiffres décimaux sont gardés tels qu'écrits. Négatif, signe final, parenthèses, `-` seul, lettres restantes, groupes cassés (`1,00,000`, `1071.000`, `154,000,00`) : `invalid`, rien n'est deviné.
- **Quantités (`normalize_quantity`) :** retire un marqueur `x` / `X` en tête ou en fin et une unité alphabétique finale (`x2`, `2X`, `2 x`, `2Prs` donnent `2`) ; le reste est un nombre avec au plus un séparateur décimal (`0,5` donne `0.5`, `1.00` reste `1.00`). Zéro est accepté. Autre forme (`*2`, `1.2.3`, texte) : `invalid`.
- **Non converti :** les sous-articles `menu[].sub`, les remises `menu[].discountprice` et `void_menu` (un avertissement du document par nature, avec le nombre d'éléments) ; les paiements (`cashprice`, `changeprice`, `creditcardprice`) ; les autres clés des articles (`num`, `etc`, `itemsubtotal`, `vatyn`), ignorées sans avertissement.
- **Statistiques mesurées (1 000 documents : 800 `train`, 100 `validation`, 100 `test` ; 209 avertissements) :** mots par document : minimum 5, médiane 20, maximum 135 ; aucun mot ignoré, aucune différence de taille d'image. Avertissements : 157 `menu.sub`, 42 `discountprice`, 1 `void_menu`, 9 listes de valeurs identiques. Champs clés (`ok` / `missing` / `invalid`, toutes partitions) : `totals.total_incl_tax` 966 / 28 / 6, `totals.subtotal` 657 / 338 / 5, `totals.tax_total` 432 / 555 / 13 ; les neuf autres champs sont `not_annotated` partout. Lignes d'articles : 2 577, par document minimum 1, médiane 2, maximum 22. Colonnes (`ok` / `missing` / `invalid`) : `description` 2 565 / 8 / 4, `quantity` 2 322 / 246 / 9, `unit_price` 734 / 1 840 / 3, `line_total` 2 550 / 18 / 9. Les `invalid` sont des annotations non numériques ou hors des formes décrites ci-dessus (`-` seul, pourcentages mêlés au montant, préfixe `*`, groupes de chiffres cassés, plusieurs valeurs différentes) ; aucune colonne ne dépasse 2 % d'`invalid` hors annotations négatives ou non numériques.

### FUNSD, formulaires numérisés bruités

- **Nom du registre :** `funsd`
- **Contenu :** 199 formulaires numérisés bruités, avec images et annotations JSON (blocs de texte, positions, liens entre champs).
- **Version / révision épinglée :** `1.0` (archive statique sans numéro de version : l'empreinte SHA-256 fait foi).
- **Source exacte :** archive officielle `https://guillaumejaume.github.io/FUNSD/dataset.zip`, page du jeu <https://guillaumejaume.github.io/FUNSD/>.
- **Licence et usage autorisé :** Usage recherche non commercial. Pas de redistribution.
- **Citation :** G. Jaume, H. K. Ekenel, J.-P. Thiran, FUNSD: A Dataset for Form Understanding in Noisy Scanned Documents, ICDAR-OST 2019.
- **Langues :** anglais.
- **Partitions officielles :** `training_data` (149 formulaires) et `testing_data` (50 formulaires).
- **Usage dans le projet :** E5, qualité de l'OCR (CER, WER) sur documents numérisés dégradés.
- **Taille et empreinte :** 1 fichier `dataset.zip`, 16 838 830 octets (16,0 Mio). SHA-256 : `c31735649e4f441bcbb4fd0f379574f7520b42286e80b01d80b445649d54761f`. L'archive contient aussi des fichiers `__MACOSX` sans intérêt, extraits tels quels.
- **Limites connues :** formulaires et non factures ; petite taille ; anglais seulement.

### RVL-CDIP, classe « invoice »

- **Nom du registre :** `rvl_cdip_invoice`
- **Contenu :** images de factures numérisées en niveaux de gris, sans annotation de champs, au format parquet (colonnes `image` et `label`).
- **Version / révision épinglée :** `fad615c9ceae` (commit `fad615c9ceaecb4476b0a01f29c0a15b276b3a2b`).
- **Source exacte :** miroir public Hugging Face `chainyo/rvl-cdip-invoice`, qui ne contient que la classe `invoice` de RVL-CDIP, téléchargé par `https://huggingface.co/datasets/chainyo/rvl-cdip-invoice/resolve/fad615c9ceaecb4476b0a01f29c0a15b276b3a2b/data/<fichier>`. L'archive complète de RVL-CDIP (environ 38 Go) n'est pas téléchargée. Jeu d'origine : <https://www.cs.cmu.edu/~aharley/rvl-cdip/>.
- **Licence et usage autorisé :** Usage recherche (IIT-CDIP, Legacy Tobacco Documents). RVL-CDIP est un sous-ensemble de IIT-CDIP (Legacy Tobacco Document Library) ; les conditions sont celles de l'Université de Californie à San Francisco. Pas de redistribution. La carte du miroir indique `license: other`.
- **Citation :** A. W. Harley, A. Ufkes, K. G. Derpanis, Evaluation of Deep Convolutional Nets for Document Image Classification and Retrieval, ICDAR 2015.
- **Langues :** anglais.
- **Partitions officielles :** le miroir expose une seule partition `train` de 19 947 images ; les partitions officielles de RVL-CDIP (entraînement, validation, test) ne sont pas conservées. Un découpage fixé par graine sera enregistré.
- **Usage dans le projet :** E5, classification des documents et robustesse de la chaîne sur des scans de factures variés.
- **Taille et empreinte :** 5 fichiers, 2 115 883 366 octets (1,9 Gio au total).

| Fichier | Octets | SHA-256 |
|---|---|---|
| `train-00000-of-00005.parquet` | 422 803 027 | `f8eee0665cb93f2f2227b250865038f1ca2e9904e36b8804ec043a6b8d656627` |
| `train-00001-of-00005.parquet` | 416 424 609 | `9cc92ab70d50cb833cffaf095fbfb887c44012604d21551793d05b3b66b26211` |
| `train-00002-of-00005.parquet` | 422 892 106 | `10f99a0ee07976444a2464d28b6b7eb601af62dcd7c32c2be73d8b0a1d9e6bfc` |
| `train-00003-of-00005.parquet` | 423 234 941 | `2fa109337873d7b04d9fdae6a950c116b96f71f39d62587dd431337f0a5f9864` |
| `train-00004-of-00005.parquet` | 430 528 683 | `a0104ed2dabcb5c133784fd9ec251f7c63f47f75ba63819e46290af8079bf06d` |

- **Limites connues :** images de basse qualité (1 000 pixels au plus), sans vérité terrain de champs ; la provenance du miroir est tierce.

### CUAD v1, contrats commerciaux annotés

- **Nom du registre :** `cuad`
- **Contenu :** 510 contrats commerciaux (PDF et texte) et plus de 13 000 annotations en 41 catégories de clauses, au format JSON de type SQuAD (`CUAD_v1.json`), avec `master_clauses.csv` et les fichiers `label_group_xlsx`.
- **Version / révision épinglée :** `1.0` (enregistrement Zenodo 4595826).
- **Source exacte :** `https://zenodo.org/records/4595826/files/CUAD_v1.zip?download=1`. Zenodo publie la somme MD5 `c38f490a984420b8a62600db401fafd5`, vérifiée sur le fichier téléchargé.
- **Licence et usage autorisé :** CC BY 4.0, usage libre avec mention de la source.
- **Citation :** D. Hendrycks, C. Burns, A. Chen, S. Ball, CUAD: An Expert-Annotated NLP Dataset for Legal Contract Review, NeurIPS 2021.
- **Langues :** anglais.
- **Partitions officielles :** l'archive Zenodo ne fournit pas de découpage entraînement / test ; un découpage par graine sera enregistré.
- **Usage dans le projet :** E2, jeu d'évaluation de la recherche de clauses (Recall@k, MRR). Module M2.
- **Taille et empreinte :** 1 fichier `CUAD_v1.zip`, 105 883 672 octets (100,9 Mio). SHA-256 : `88b694d99007d39777fa44cd72daf8297773d285dc3eab0091ba32078888d18e`. Extraite : 1 051 fichiers.
- **Limites connues :** contrats américains en anglais, issus de dépôts boursiers ; peu de clauses de prix détaillées au sens d'une facture. Les noms de fichiers sont longs : sous Windows, l'extraction utilise le préfixe de chemins étendus.

### DocILE, factures et documents commerciaux

- **Nom du registre :** `docile`
- **Contenu :** factures et documents commerciaux réels annotés (champs clés et lignes d'articles, avec positions), environ 6 700 pages annotées.
- **Version / révision épinglée :** `labeled-trainval` (archive annotée d'entraînement et de validation).
- **Source exacte :** `https://docile-dataset-rossum.s3.eu-west-1.amazonaws.com/{token}/labeled-trainval.zip`, schéma d'URL tiré du script officiel `download_dataset.sh` du dépôt `rossumai/docile`. Page du jeu : <https://docile.rossum.ai/>.
- **Licence et usage autorisé :** Usage recherche, accès sur demande. Recherche non commerciale après accord de Rossum, pas de redistribution.
- **Citation :** Š. Šimsa et al., DocILE Benchmark for Document Information Localization and Extraction, ICDAR 2023.
- **Langues :** anglais.
- **Partitions officielles :** `train` et `val` dans l'archive `labeled-trainval`.
- **Usage dans le projet :** E1, extraction des champs et des lignes sur des mises en page réelles et variées.
- **Taille et empreinte :** inconnues tant que l'accès n'est pas accordé (`null` dans le registre). Après le premier téléchargement, elles sont affichées et notées dans `.fetch.json`. Aucun téléchargement n'a été fait pour ce document : le jeton n'était pas disponible.
- **Limites connues :** accès sur demande ; si l'accès tarde, SROIE, CORD v2 et FUNSD servent de repli (ADR-0005).
