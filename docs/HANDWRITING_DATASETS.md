# Public handwriting sources found online

I searched for *filled handwritten forms* that could act as test data. Key finding:
most public datasets are line/word images rather than administrative forms, but they are
still useful for testing and fine-tuning the reader. Two real line images from RIMES are
already downloaded in `external_samples/`.

## Best fits

| Source | What it contains | Language | Link | Fit |
| --- | --- | --- | --- | --- |
| **KHATT** | 1,000 *filled forms*, 4 pages each, 1,000 writers, scans at 200/300/600 dpi, ground truth at page/paragraph/line level | Arabic | [KFUPM dataset](http://khatt.ideas2serve.net/KHATTDownload.php), [paper](https://www.sciencedirect.com/science/article/abs/pii/S0031320313003300), [mirror](https://gts.ai/dataset-download/khatt-arabic-dataset/) | **Best overall**: actual filled forms with handwriting and truth |
| **IFN/ENIT** | 2,265 filled forms, 411 writers, Tunisian village names + postcodes, 300 dpi, word-level ground truth | Arabic (Tunisian) | [paper](https://www.researchgate.net/publication/228904501_IFNENIT-database_of_handwritten_Arabic_words) | **Best for Tunisia**: same country, names and digits |
| **AHAWP** | 82 filled template forms scanned at 300 dpi; alphabets, words, paragraphs cropped with per-writer data | Arabic | [Mendeley Data](https://data.mendeley.com/datasets/2h76672znt/1), [paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC8866147/) | Good for writer variety, name-like words |
| **Muharaf** | 1,216 public manuscript images + annotations (Zenodo); 428 more by request | Arabic | [Zenodo](https://zenodo.org/records/11492215), [GitHub](https://github.com/mehreenmehreen/muharaf) | Good for cursive historical-style text; large downloads (1.3–4.6 GB) |
| **ARABASE** | A4 forms with predefined boxes: city names, amounts, digits, signatures; many Tunisian writers | Arabic/French | [survey with link](https://www.mdpi.com/2313-433x/10/1/18) | Very close to our field-box layout |
| **RIMES-2011 line** | 12.1k French handwritten text lines, 300 dpi letters, parquet on Hugging Face | French | [Hugging Face](https://huggingface.co/datasets/Teklia/RIMES-2011-line) | Already sampled locally; tests French handwriting |

## What I downloaded into the workspace

- `external_samples/rimes_line_0.jpg` — “J'ai perdu mon emploi depuis 3 mois et je me”
- `external_samples/rimes_line_1.jpg` — “retrouve en grande difficulté financière.”
- `external_samples/muharaf_trial_15_untrained.zip` and `public_summary_and_keywords.zip`
  — configuration/annotation files for the Muharaf dataset (no images in the small ZIPs).

Baseline check with local Tesseract on those two real French handwriting lines:
line 0 returned **empty**, line 1 returned **garbage with high confidence**. This is the
concrete reason the review step exists and why a handwriting model is needed.

## Recommended next step with public data

1. Download **IFN/ENIT** (Tunisian names/digits) or a small subset of **KHATT** on your
   GPU PC. Both have ground truth, so you can measure character error rate before/after
   fine-tuning.
2. Use the line crops to evaluate `HTTPBackend` + Surya and Tesseract side by side.
3. Use your own reviewed corrections (from `tools/export_training_data.py`) for the final
   fine-tune: public data teaches general handwriting, your data teaches *your* forms and
   vocabulary.

## Licence caution

These are research datasets with different licences (some CC BY-NC-SA, some require a
request). Check the terms before training a model you intend to deploy. Do not mix
public handwriting images with children's personal records in the same unmanaged folder.
