# Gemma Design V6.1

[Live Arabic storefront](https://steoward.github.io/unfuckin-slop/) · [Training log on Modal](https://modal.com/apps/steoward/main/ap-lodWdOVYPPYbjRrW1HcPZ2) · [Split and metrics](human_evaluation.json)

## What changed

The default aesthetic critic in the skill now runs a Bradley–Terry preference model on frozen EmbeddingGemma 2 image embeddings. The learned head ships with the skill in human_preference.npz. It can run without the private design catalog. The previous V6 synthetic detectors remain available for defects and motion. They no longer select the preferred aesthetic. This release leaves the base encoder and LoRA weights unchanged.

Use the configured Python runtime with two or more matched screenshots. Keep the viewport, content, motion state and zoom consistent when comparing alternatives.

```sh
python human_critic.py version-a.png version-b.png
```

The higher score predicts a preference. Raw scores are uncalibrated and only differences within matched views have meaning. Human review, legibility, accessibility, responsiveness and working controls take precedence.

## Data and experiment

We used the [Calista comparison-based dataset](https://github.com/calista-ai/website-aesthetics-datasets/tree/b45fb864e819425f5dbf43023c7c2000484b8822/comparison-based-dataset) by Alexandros Delitzas, Kyriakos C. Chatzidimitriou and Andreas L. Symeonidis, [Calista, 2023](https://doi.org/10.1016/j.ijhcs.2023.103019). Copyright 2020 Calista AI, [MIT license](https://github.com/calista-ai/website-aesthetics-datasets/blob/b45fb864e819425f5dbf43023c7c2000484b8822/LICENSE). No participant records or original website screenshots are included here.

We froze a seeded 70/30 website split before training. Of 5,094 human votes, 2,489 were between training sites, 448 between test sites, and 2,157 crossed the boundary and were discarded. We chose feature block weighting and regularization by five-fold, website-disjoint validation on the 70 training sites. Only training features and comparisons entered the fit function. The selected head uses the 768 image features and zero weight on all 31 hand-crafted image statistics.

| Predictor | Individual votes predicted | Agreement |
| --- | ---: | ---: |
| Old V6 synthetic corruption head | 208 / 448 | 46.43% |
| V6.1 human-trained head | 288 / 448 | 64.29% |

The held-out set has 30 websites. Comparisons sharing sites are correlated. V5 offered retrieval without a human preference scorer, so there is no V5 classification baseline. The dataset was not collected specifically for Arabic stores or mobile browsing.

## Sahwa case study

We compared the previous V5 cup design with two farm variants. The ivory variant led the full-bleed farm variant in four of five viewport sizes. The final tablet layout was adjusted to prevent wrapping and rescored against V5. [Final raw scores](sahwa_scores.json) record the predictions on reduced-motion Chrome captures at 1440×900, 1280×720, 1024×768, 390×844 and 430×932. The ivory layout scored higher in all five. This was a selection exercise using one critic. The five screen sizes are not independent votes. Nobody in Calista reviewed Sahwa. The demo has no live payments, shipping or customer accounts.

## Reproduction

Use a fresh directory, the repository's Gemma runtime for encoding, and an environment with Modal, NumPy and Pillow for training. The optional previous model argument accepts the original V6 diagnostic checkpoint. The public human head works independently.

```sh
python human_features.py .slop-cache/calista fetch
python human_features.py .slop-cache/calista encode
python -m modal run modal_human.py --directory .slop-cache/calista
```

For the published run, modal_vision_features.py extracted the embeddings on an L40S with the existing offline model cache. Its gpu.npy output was used as features.npy. The CPU path can give small numerical differences. The diagnostic checkpoint was supplied for the baseline. The training entry point refuses to overwrite a checkpoint. The published head SHA-256 is c76a581a6a3e7d7e5bb19b01beb937eaa18dd9f60516b612c0e538fc32356eea.
