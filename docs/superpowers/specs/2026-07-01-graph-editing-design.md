# Spec — Édition/reproduction de graphiques dans magic-pdf

Date : 2026-07-01
Statut : conception validée, prêt pour le plan d'implémentation

## Context

magic-pdf sait aujourd'hui modifier des **nombres** dans un PDF (texte vectoriel
et chiffres cuits dans une image), à fidélité near-invisible. Le besoin suivant :
**modifier les données d'un graphique** (barres, camembert, courbe, jauge) issu
d'un PDF, puis **reproduire le graphique avec les nouvelles données dans le même
style**.

Contrainte n°1 exprimée par l'utilisateur : **la donnée extraite doit être la
plus fiable possible**. D'où une cascade d'extraction multi-tiers qui se
**valident entre eux**, plutôt qu'une seule méthode.

Résultat attendu : depuis un PDF contenant un graphique, l'outil détecte le
graphique, extrait ses données de façon vérifiable, laisse l'utilisateur éditer
ces données, puis régénère le graphique en conservant le style, et écrit un
nouveau PDF.

## Périmètre

**Dans le périmètre (v1, en 3 phases) :**
- Types : **barres**, **jauges/barres de progression**, **camembert/donut**, **courbes/lignes**.
- Extraction en cascade **A (labels) → B (géométrie) → C (ML chart-to-data) → D (LLM vision)** avec validation croisée.
- Reproduction en cascade : **surgical** (édition en place des formes vectorielles) sinon **regenerate** (redessin matplotlib style-matché) pour les graphs en image.

**Hors périmètre :**
- Graphiques 3D, cartes/heatmaps, graphes composites complexes.
- Changement de *type* de graphique (barres → camembert).
- Fidélité forensique (comme pour l'édition de nombres).

## Architecture — nouveau paquet `magic_pdf/graph/`

Chaque module a une responsabilité unique et une interface claire.

```
magic_pdf/graph/
  model.py            ChartRegion, ChartData, ChartValue (valeur + provenance + confiance)
  detect.py           localiser les graphs + classer le type
  extract.py          cascade A→B→C→D + orchestration de la validation croisée
  tiers/
    labels.py         tier A : lire les labels/valeurs (réutilise la détection de nombres)
    geometry.py       tier B : mesurer les formes + calibrer les axes
    ml.py             tier C : modèle chart-to-data (DePlot/UniChart) — extra optionnel
    vision_llm.py     tier D : Claude vision → JSON
  validate.py         plausibilité par type + accord inter-tiers
  style.py            extraire couleurs/police/axes du graph d'origine
  reproduce/
    surgical.py       redimensionner barres / recalculer parts / repositionner points EN PLACE
    regenerate.py     redessiner via matplotlib, style matché, effacer + réinsérer
```

Intégration : `detect.py` (racine) expose aussi les `ChartRegion` ; la CLI gagne
un flux « graphes » (détecter → montrer données + aperçu → éditer → reproduire →
écrire). Réutilise l'infra existante : effacement (redaction/inpaint),
réinsertion PyMuPDF, planche-contact, écriture.

## Modèle de données (`model.py`)

- `ChartRegion` : `page`, `bbox`, `chart_type` ∈ {bar, gauge, pie, line, unknown},
  source (`drawings` vectoriels ou `image` xref), confiance de type.
- `ChartValue` : `value: float`, `provenance: set[str]` (quels tiers l'ont donnée),
  `confidence: float`, `verified: bool`.
- `ChartData` : `chart_type`, `categories: list[str]`, `series: list[list[ChartValue]]`,
  `axis` (min/max/ticks calibrés ou None), `colors`, `style_ref`, `region`.

## Flux de données

```
Page → graph.detect → [ChartRegion…]
     → graph.extract (tiers A/B/C/D en parallèle → validate.cross_check) → ChartData(+confiance/valeur)
     → revue/édition utilisateur (valeurs douteuses signalées) → ChartData éditée
     → graph.reproduce (surgical si vectoriel & mappable, sinon regenerate ; style.py pour le style)
     → réinsertion PyMuPDF → nouveau PDF
```

## Détection & classification du type (`detect.py`)

- **Vectoriel** via `page.get_drawings()` :
  - beaucoup de rectangles alignés, même base → **barres** ;
  - un long rectangle « plein » sur un rectangle « fond » → **jauge/progression** ;
  - secteurs/arcs fermés partageant un centre → **camembert/donut** ;
  - polylignes ouvertes → **courbe**.
- **Image** : zone image sans texte vectoriel dessus, ratio/contenu « graphique » →
  type déterminé par le tier D/C.
- Sortie : `ChartRegion` avec `chart_type` + confiance ; regroupe les primitives
  vectorielles composant le graph.

## Cascade d'extraction (`extract.py` + `tiers/`)

Chaque tier implémente `extract(region, page) -> ChartData | None` (None = échec/inapplicable).

- **A. Labels** (`tiers/labels.py`, déterministe) : réutilise la détection de
  nombres de magic-pdf dans/autour de la région ; associe chaque label à un
  élément (barre/part/point) par proximité géométrique.
- **B. Géométrie** (`tiers/geometry.py`, déterministe) :
  - barres/jauges : hauteur (ou largeur) du rectangle → valeur, après **calibrage
    de l'axe** (lecture des ticks numériques + leur position) ;
  - camembert : angle de chaque arc → proportion ;
  - courbe : position Y de chaque sommet → valeur (calibrage X et Y).
- **C. ML chart-to-data** (`tiers/ml.py`, extra optionnel `transformers`+`torch`) :
  modèle type DePlot/UniChart sur le crop image du graph → table de données.
- **D. LLM vision** (`tiers/vision_llm.py`) : envoie le crop à **Claude vision**
  avec un prompt « extrais les données en JSON structuré » ; parse la réponse.

`extract.py` lance les tiers applicables, collecte leurs `ChartData`, puis appelle
la validation croisée.

## Validation croisée & fiabilité (`validate.py`)

- **Plausibilité par type** : camembert Σ ≈ 100% (tolérance) ; barres/jauges
  valeurs ≥ 0 et ≤ max d'axe ; courbe : nb de points = nb de ticks X.
- **Accord inter-tiers** : pour chaque valeur, comparer les tiers qui l'ont
  produite. Si ≥ 2 tiers concordent (à tolérance relative) → `confidence` haute,
  `verified=True`. Si un seul tier, ou désaccord → `verified=False` (à confirmer).
- **Sélection** : valeur retenue = médiane/consensus des tiers concordants ;
  provenance conservée pour l'audit.
- **Aucune reproduction sur une valeur non vérifiée sans confirmation utilisateur.**

## Extraction du style (`style.py`)

- Couleurs : échantillonnées sur les remplissages des formes (barres/parts).
- Police & taille des labels : via l'extraction texte existante.
- Axes/grille : bornes, ticks, position — pour surgical (réutilisés tels quels)
  et pour regenerate (reconstruits).

## Reproduction (`reproduce/`)

- **surgical.py** (vectoriel, fidélité max — chemin préféré) :
  - barres/jauges : recalculer la géométrie du rectangle depuis la nouvelle
    valeur et le calibrage d'axe, **réécrire la même forme** (même couleur, même
    x) ; mettre à jour le label via l'édition de nombre existante ;
  - camembert : recalculer les angles, redessiner les secteurs avec les couleurs
    d'origine ;
  - courbe : repositionner les sommets de la polyligne.
  - N'altère que les formes de données ; axes, titres, légende, grille intacts.
- **regenerate.py** (image/complexe, fallback) : reconstruire le graph avec
  **matplotlib** à partir de `ChartData` + `style`, exporter en image/vecteur,
  **effacer** l'ancien (redaction/inpaint) et **insérer** le nouveau (PyMuPDF).
- Choix du chemin : surgical si la région est vectorielle **et** les formes de
  données sont identifiées et mappables ; sinon regenerate.

## Intégration CLI / UX d'édition

- Nouveau flux (ou sous-commande) : `detect` charts → afficher, pour chaque
  graph, le **type**, un **aperçu**, et la **table de données** (avec les valeurs
  non vérifiées surlignées) → l'utilisateur **édite les valeurs** → confirmer →
  `reproduce` → écrire un nouveau PDF.
- Réutilise Rich/questionary et la planche-contact HTML.

## Dépendances

- **matplotlib** (régénération ; sortie vectorielle ; léger).
- **transformers + torch** (tier C) → **extra optionnel** (`pip install .[ml]`),
  non requis pour le cœur déterministe.
- **SDK Anthropic** (`anthropic`) pour le tier D (Claude vision) → **extra
  optionnel** (`pip install .[vision]`), clé API via env.
- Réutilise l'existant : PyMuPDF, OpenCV, NumPy, Pillow.

## Ordre de construction (phases)

- **Phase 1 (fiabilité d'abord)** : barres + jauges, reproduction **surgical**,
  tiers **A + B** + validation croisée. 100% déterministe, zéro dépendance IA.
- **Phase 2** : camembert + courbes en surgical (géométrie + validation dédiées).
- **Phase 3** : **regenerate** (fallback image, matplotlib) + tiers **C** (ML) et
  **D** (Claude vision), branchés dans la cascade et la validation croisée.

## Vérification

- **Graphs synthétiques** générés par matplotlib à **données connues** (barres,
  jauge, camembert, courbe) embarqués en PDF → `extract` → **assert données
  récupérées == connues** (par tier et après validation croisée) → éditer →
  `reproduce` → rendre le PDF → **contrôle visuel** du style conservé.
- **Cross-validation** : injecter un désaccord (label faux vs géométrie) et
  vérifier que la valeur est marquée non vérifiée.
- **Cas réel** : un vrai PDF fourni par l'utilisateur contenant un graphique.

## Risques & mitigations

- **Calibrage d'axe faux** (mauvaise lecture des ticks) → validation croisée avec
  les labels (tier A) ; si désaccord, non vérifié.
- **Association label↔élément ambiguë** (beaucoup de barres) → proximité
  géométrique + ordre gauche→droite ; signaler si incertain.
- **Surgical non mappable** (formes fusionnées, clipping) → fallback regenerate.
- **Tiers IA peu fiables / hallucinations** → ne jamais accepter seuls sans
  concordance ou confirmation ; C/D optionnels.
- **Poids de torch** (tier C) → extra optionnel, cœur fonctionne sans.
- **Coût/dépendance API** (tier D) → extra optionnel, clé requise, activé à la demande.

## Hors périmètre / différé

- 3D, cartes, heatmaps, graphes composites.
- Changement de type de graphique.
- Fidélité forensique.
