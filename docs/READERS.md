# Handwriting readers: Surya, Surya ONNX, PaddleOCR; own server or MaaS

Checked in November 2026. **No real Surya or PaddleOCR model has been run with this
project**, so everything about accuracy below comes from others' tests.

## Start here: the AI reader built into the app

```bash
sudo pacman -S llama-cpp ggml-vulkan      # once; ggml-vulkan lets a graphics card help
bash tools/start_reader.sh                # terminal 1; first start downloads about 3.6 GB
python app.py                             # terminal 2 (your virtual environment)
```

The main page says whether the reader is running; *Automatic* then uses it. Model:
[Nuqta Arabic OCR 4B](https://huggingface.co/SalahALHaismawi/Nuqta-Arabic-OCR-4B-GGUF)
(Apache 2.0, files from its authors). **It has not been run with this project**; the
connection was tested against a stand-in server.

What research in November 2026 found:

| Finding | Source |
| --- | --- |
| Nuqta 4B: about 11 % character errors on handwritten Arabic lines (KHATT), 28 % on old manuscripts (Muharaf). Authors' own tests; French is not mentioned | [model card](https://huggingface.co/SalahALHaismawi/Nuqta-Arabic-OCR-4B) |
| Black-and-white conversion, noise removal and contrast boosting made an AI reader worse on handwriting (tested on another model), so the app now sends the grey scan | [arXiv 2608.22366](https://arxiv.org/pdf/2608.22366) |
| Children's Arabic handwriting remains very hard: even the best model there got about half of the words wrong or worse | [arXiv 2611.32211](https://arxiv.org/html/2611.32211) |
| Falcon-OCR-Arabic reports good handwriting results, but no downloadable model was found | [TII post](https://huggingface.co/blog/tiiuae/falcon-ocr-arabic) |

Reddit pages could not be searched with the tools used for this research.

How to measure the reader on your own forms and improve it step by step (test set,
settings to compare, second reader, fine-tuning, data protection) is in
`docs/MEASURE_AND_IMPROVE.md`.

Other models in llama.cpp format can be tried with
`READER_MODEL=user/repo-GGUF:Q4_K_M bash tools/start_reader.sh`; set `OCR_VLM_PROMPT` if the
model needs different instructions (for example for French). Compare on your own forms with
`tools/compare_readers.py` (steps below).

## Short answer

Feasible as a **draft reader that a person confirms**. Not reliable enough to fill
records without review. This app already finds the fields and sends each crop to a reader,
so changing reader does not change the rest.

## The three suggestions

| | Surya | "Surya ONNX" | PaddleOCR |
| --- | --- | --- | --- |
| What it is | 689M-parameter vision-language model | A third party's ONNX conversion of the older Surya OCR 2. No official one was found | Toolkit with small line readers and the larger PaddleOCR-VL |
| Arabic | Yes. Its own benchmark: 45.4 % | As the original version | `arabic_PP-OCRv5_mobile_rec` (81.3 % on its own test set) or PaddleOCR-VL. The newer PP-OCRv6 has no Arabic |
| French | Yes | Yes | `latin_PP-OCRv5_mobile_rec` (84.7 %) |
| Licence | Code Apache 2.0; weights free only for research, personal use and small startups. **Check whether your organisation needs a commercial licence** | Same weight terms | Apache 2.0 |
| Hardware | NVIDIA GPU (vLLM in Docker/Podman) or CPU / Apple (llama.cpp) | Only CPU builds were verified by its author | Line readers are small; VL needs more |
| In this project | `HW_OCR_ENGINE=surya` | Not connected | `HW_OCR_ENGINE=paddle` (line readers) |

The percentages come from different tests and **cannot be compared with each other**.

## Handwriting evidence

One 2026 study ([arXiv 2610.25235](https://arxiv.org/html/2610.25235)), Arabic handwriting,
character error rate (lower is better):

| Datalab API | Azure | Google | Surya | KATIB | PaddleOCR-VL | Tesseract |
| --- | --- | --- | --- | --- | --- | --- |
| 0.170 | 0.171 | 0.177 | 0.251 | 0.307 | 0.444 | 0.759 |

Limits: only 10 pages, and the reference text was produced by another AI model, not by
people. It did not test the PP-OCRv5 Arabic line reader. Surya was the best model that
could be self-hosted; 0.25 means roughly one character in four wrong. It used about 2 GB
of GPU memory and 19 seconds per page on an RTX A6000.

## Own server or MaaS

| | Own PC / server | MaaS (hosted API) |
| --- | --- | --- |
| Children's data | Stays with you | Sent to a company, often abroad |
| Handwriting accuracy | Lower in the study above | Higher in the study above |
| Cost | Hardware and upkeep | Per page (Datalab about US$10 per 1000 pages) |
| In this app | Works: localhost or private IP | **Blocked on purpose**; needs a code change |

Tunisian Law 2004-63 ([text](https://www.ins.tn/sites/default/files/2020-04/Loi%2063-2004%20Fr.pdf)):
processing a child's data needs the guardian's consent and a family judge's authorisation
(art. 28), health data is restricted (art. 14, 62), and transfer abroad has extra
conditions (art. 50-52). A replacement law was under discussion in 2026. This is not legal
advice; ask your legal contact or the INPDP.

## How to decide (a small trial)

1. Fill some blank forms with invented names, by hand, by several people.
2. Scan them, run the app with the **manual** reader, tick "These scans may be used to
   improve the reader" (invented data only) and type the true values.
3. `python3 tools/export_training_data.py`
4. Start one server per reader:

```bash
pip install surya-ocr
HW_OCR_ENGINE=surya HW_OCR_PORT=8070 python3 tools/handwriting_server.py

# use a separate virtual environment if the two installs conflict
pip install paddleocr paddlepaddle
HW_OCR_ENGINE=paddle HW_OCR_PORT=8071 python3 tools/handwriting_server.py
```

5. Compare:

```bash
python3 tools/compare_readers.py surya=http://127.0.0.1:8070/recognize \
                                 paddle=http://127.0.0.1:8071/recognize
```

Notes: the comparison covers single-line fields only. The PaddleOCR connection was tested
with a stand-in, not the real library; first check that Arabic comes out in the right
order. The default Paddle model reads Arabic; set
`HW_PADDLE_MODEL=latin_PP-OCRv5_mobile_rec` to try French. Without a GPU, raise the app's
waiting time, for example `OCR_TIMEOUT=300`.

## Sources

- Surya: <https://github.com/datalab-to/surya>, <https://pypi.org/project/surya-ocr/>
- Third-party ONNX: <https://huggingface.co/Prince-1/Surya-Ocr-2-Onnx/blob/main/README.md>
- PaddleOCR: <https://github.com/PADDLEPADDLE/PADDLEOCR>
- PaddleOCR multilingual models: <https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.en.md>
- PaddleOCR-VL: <https://huggingface.co/PaddlePaddle/PaddleOCR-VL>
