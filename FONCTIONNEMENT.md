# Fonctionnement de magic-pdf — étapes & outils

Ce document explique **comment le programme modifie les nombres d'un PDF**, étape
par étape, et **quelle bibliothèque** fait quoi. On suit le voyage d'un nombre
(ex. `180 → 250`) de l'entrée à la sortie.

## Vue d'ensemble

```
PDF ─▶ 1.LECTURE ─▶ 2.DÉTECTION ─▶ 3.ROUTAGE ─▶ 4.CHOIX ─▶ 5.ÉDITION ─▶ 6.ÉCRITURE ─▶ nouveau PDF
```

Le fil conducteur est un objet **`EditPlan`** = une liste de **`Candidate`**
(un nombre détecté, avec son id, sa page, sa position, sa police, sa route).
Défini dans [magic_pdf/models.py](magic_pdf/models.py).

## Les outils (bibliothèques)

| Bibliothèque | Import | Rôle |
|---|---|---|
| **PyMuPDF** | `import fitz` | Le moteur PDF : lire texte/polices/images, effacer, réinsérer, sauver. (Le paquet PyPI s'appelle `pymupdf`, le module s'importe `fitz`.) |
| **fontTools** | `fontTools` | Inspecter une police : quels glyphes (chiffres) elle contient. |
| **freetype-py** | `freetype` | Charger/rasteriser des polices. |
| **Tesseract** | `pytesseract` | OCR : lire les chiffres « cuits » dans une image/scan. |
| **OpenCV** | `cv2` | Traitement d'image : effacer le fond, inpainting, coller des glyphes. |
| **NumPy** | `numpy` | Calcul sur les tableaux de pixels. |
| **Pillow** | `PIL` | Décoder/encoder les images, générer les aperçus PNG. |
| **Rich** | `rich` | Le tableau des nombres dans le terminal. |
| **questionary** | `questionary` | Les cases à cocher + la saisie des nouvelles valeurs. |

---

## Étape 1 — Lecture ([magic_pdf/loader.py](magic_pdf/loader.py))

**Outil : PyMuPDF (`fitz`).**

On ouvre le PDF une seule fois. Pour chaque page, on lit le texte au format
`rawdict`, qui donne **pour chaque caractère** : la lettre, sa boîte (position
exacte), son origine (ligne de base), sa police, sa taille, sa couleur.

Cette précision au caractère est ce qui permet, plus tard, de remettre le nouveau
nombre exactement au bon endroit et dans le bon style.

Le loader traduit aussi chaque span en un `SpanInfo` normalisé (peint ? invisible ?
glyphes disponibles ?) que l'étape de routage utilisera.

## Étape 2 — Détection ([magic_pdf/detect.py](magic_pdf/detect.py))

Deux sources de nombres :

- **Texte vectoriel** (`detect_vector_candidates`) : on recolle les caractères
  d'un span, et une **expression régulière** `\d+(?:[.,/\-]\d+)*` repère les
  nombres — y compris `8,6` ou `13-59`. Pour chacun on note sa boîte, sa police,
  sa couleur, ses origines.
- **Image / scan** (`detect_raster_candidates`) : si Tesseract est installé, on
  fait de l'**OCR** sur les zones image pour trouver les chiffres dessinés dans
  une photo (voir [magic_pdf/ocr.py](magic_pdf/ocr.py)).

Puis deux nettoyages :
1. **Dédoublonnage** : on supprime les détections OCR qui tombent sur du vrai
   texte vectoriel (l'OCR relit alors du texte déjà disponible en mieux).
2. **Ordre de lecture** : on trie les nombres haut→bas, gauche→droite, pour que
   les `#id` soient logiques dans la planche-contact.

## Étape 3 — Routage ([magic_pdf/classify.py](magic_pdf/classify.py))

Chaque nombre part vers un des deux pipelines. La décision se prend sur **la
visibilité du texte**, PAS sur le nom de la police :

- texte réellement peint + glyphes exploitables → **VECTOR** (route A) ;
- texte invisible (calque OCR) ou dessiné dans une image → **RASTER** (route B).

C'est important : certains PDF (Adobe, ABBYY) ajoutent un calque de texte
invisible par-dessus un scan — se fier au nom de police se tromperait, se fier à
la visibilité non.

## Étape 4 — Choix ([magic_pdf/preview.py](magic_pdf/preview.py) + [magic_pdf/review.py](magic_pdf/review.py))

**Outils : Pillow (aperçus), Rich + questionary (terminal).**

- On génère une **planche-contact HTML** (une petite image de chaque nombre +
  son id) ouverte automatiquement dans le navigateur.
- Dans le terminal, **questionary** te laisse cocher les nombres à changer et
  **taper** les nouvelles valeurs ; **Rich** affiche le tableau récapitulatif.
- En mode `--edits fichier.json`, on saute cette étape et on lit directement un
  mapping `id → nouvelle valeur`.

## Étape 5 — Édition ([magic_pdf/apply.py](magic_pdf/apply.py) répartit selon la route)

`apply.py` regroupe les éditions par page et par route, puis appelle le bon éditeur.

### Route A — Vectoriel ([magic_pdf/edit/vector.py](magic_pdf/edit/vector.py))

*(C'est ce pipeline qui a modifié le media kit.)*

**Outils : PyMuPDF + fontTools/freetype + les polices de [magic_pdf/fonts/](magic_pdf/fonts/).**

1. **Effacer** l'ancien nombre : une « redaction » PyMuPDF qui retire
   **uniquement les glyphes** (`fill=False`, images et graphismes conservés) —
   donc le fond (photos, dégradés, blocs de couleur) n'est pas touché.
2. **Choisir la police** (cascade, cœur de la fidélité) :
   - la **police embarquée** du PDF si elle contient déjà les nouveaux chiffres
     (idéal, rendu identique) ;
   - sinon la **police complète assortie** groupée dans
     [magic_pdf/fonts/](magic_pdf/fonts/) (Montserrat, Archivo Black, polices
     libres Google Fonts) — c'est ce qui débloque `77 → 99` quand le `9`
     n'était pas dans le sous-ensemble embarqué ;
   - sinon une police standard (fonctionnel, mais visible).
   
   Le test « ce glyphe existe-t-il ? » se fait avec **fontTools/freetype**
   (voir [magic_pdf/fonts.py](magic_pdf/fonts.py)).
3. **Réinsérer** le nouveau nombre avec un `TextWriter` PyMuPDF, à la
   **largeur naturelle** (pas d'étirement → pas de déformation), **calé à droite**
   sur l'ancienne position, avec la couleur et la taille d'origine.

### Route B — Image / scan ([magic_pdf/edit/raster.py](magic_pdf/edit/raster.py))

**Outils : OpenCV + NumPy + Pillow + Tesseract.**

1. **Localiser** les chiffres dans l'image (OCR + affinage géométrique).
2. **Effacer + reconstruire le fond** ([magic_pdf/inpaint.py](magic_pdf/inpaint.py),
   OpenCV) : on gomme l'ancien chiffre et on recrée le fond (uni, dégradé,
   texture) en dessous.
3. **Redessiner** par **donor stamping** ([magic_pdf/donor.py](magic_pdf/donor.py)) :
   on **réutilise les vrais pixels** du même chiffre trouvé ailleurs sur la page →
   la police est identique automatiquement, sans avoir le fichier de police.
4. **Réinjecter** l'image éditée dans le PDF (`replace_image`), en ne touchant
   que cette image (jamais un re-rendu de toute la page).

## Étape 6 — Écriture ([magic_pdf/writer.py](magic_pdf/writer.py))

**Outil : PyMuPDF.**

On sauve un **nouveau** fichier (`…edited.pdf`). L'original n'est jamais modifié.

---

## Récapitulatif : quel module, quelle lib

| Étape | Module | Bibliothèque principale |
|---|---|---|
| 1. Lecture | [loader.py](magic_pdf/loader.py) | PyMuPDF |
| 2. Détection | [detect.py](magic_pdf/detect.py), [ocr.py](magic_pdf/ocr.py) | PyMuPDF, regex, Tesseract |
| 3. Routage | [classify.py](magic_pdf/classify.py) | (logique pure) |
| 4. Choix | [preview.py](magic_pdf/preview.py), [review.py](magic_pdf/review.py) | Pillow, Rich, questionary |
| 5a. Édition vectorielle | [edit/vector.py](magic_pdf/edit/vector.py), [fonts.py](magic_pdf/fonts.py) | PyMuPDF, fontTools, freetype |
| 5b. Édition image | [edit/raster.py](magic_pdf/edit/raster.py), [inpaint.py](magic_pdf/inpaint.py), [donor.py](magic_pdf/donor.py) | OpenCV, NumPy, Pillow, Tesseract |
| 6. Écriture | [writer.py](magic_pdf/writer.py) | PyMuPDF |
| Orchestration | [cli.py](magic_pdf/cli.py) | tout enchaîner |

## Les 2 techniques clés

- **Cascade de polices** (vectoriel) : embarquée → complète assortie → standard.
  Permet de garder la même typo même quand la police embarquée est un
  sous-ensemble qui n'a pas le nouveau chiffre.
- **Donor stamping** (image) : réutiliser les pixels d'un chiffre déjà présent
  ailleurs, au lieu d'essayer de reconstituer la police. Fidélité maximale et
  indépendant du fond.
