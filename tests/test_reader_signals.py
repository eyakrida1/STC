"""Reader safeguards: output limits, confidence signals, second reader, consent, evaluation."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from src.ocr_backends import LocalModelBackend, ink_extent, prepare_natural  # noqa: E402
from src.pipeline import process_files                                         # noqa: E402
from src.reading import (difference, fold_arabic, looks_repetitive, size_problem,  # noqa: E402
                         token_confidence)
from test_pipeline import make_scan                                            # noqa: E402


def start_server(state: dict):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            self.reply(200, {"data": [{"id": state.get("model", "nuqta.gguf")}]})

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.setdefault("requests", []).append(request)
            if "grammar" in request and state.get("reject_grammar"):
                return self.reply(400, {"error": "grammar not supported"})
            choice = {"message": {"content": state["answer"]}, "finish_reason": "stop"}
            if state.get("logprobs") and "logprobs" in request:
                choice["logprobs"] = {"content": [{"token": "x", "logprob": v} for v in state["logprobs"]]}
            self.reply(200, {"choices": [choice]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    state["server"] = server
    return state


@pytest.fixture
def server():
    state = start_server({"answer": "سامي"})
    yield state
    state["server"].shutdown()


@pytest.fixture
def second_server():
    state = start_server({"answer": "سامي"})
    yield state
    state["server"].shutdown()


def crop_with_ink():
    crop = np.full((60, 300), 255, np.uint8)
    cv2.putText(crop, "Sami", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 0, 3)
    return crop, (crop < 128).astype(np.uint8) * 255


def test_text_helpers():
    assert fold_arabic("أَحْمَد") == fold_arabic("احمد")
    assert fold_arabic("فاطمة") == fold_arabic("فاطمه")
    assert fold_arabic("١٢٣") == "123"
    assert difference("محمد", "محمد") == 0 and difference("محمد", "علي") > 0.5
    assert looks_repetitive("كلمة كلمة كلمة كلمة") and looks_repetitive("ببببببببب")
    assert not looks_repetitive("محمد بن علي") and not looks_repetitive("0000")
    assert size_problem("a" * 60, 100, 40) and size_problem("ا", 400, 40)
    assert size_problem("محمد بن علي", 300, 50) == ""
    mean, lowest = token_confidence([math.log(0.9), math.log(0.5)])
    assert mean == pytest.approx(0.7) and lowest == pytest.approx(0.5)


def test_preparation_modes_keep_the_scan_in_grey():
    crop, mask = crop_with_ink()
    raw = prepare_natural(crop, mask)
    assert raw.dtype == np.uint8 and len(np.unique(raw)) > 2 or len(np.unique(raw)) == 2
    sharp = prepare_natural(crop, mask, "sharp")
    assert sharp.shape == raw.shape and not np.array_equal(sharp, raw)
    assert prepare_natural(crop, mask, "raw", 2.0).shape[0] > raw.shape[0]
    assert ink_extent(mask)[0] > 50 and ink_extent(None) == (0, 0)


def test_output_is_capped_per_field_kind(server):
    reader = LocalModelBackend(server["url"])
    crop, mask = crop_with_ink()
    reader.recognize(crop, "ara", "", mask, "line")
    reader.recognize(crop, "num", "", mask, "comb")
    line, comb = server["requests"]
    assert line["max_tokens"] == 96 and comb["max_tokens"] == 32
    assert "digits" not in line["messages"][0]["content"][1]["text"]
    assert "digits" in comb["messages"][0]["content"][1]["text"]


def test_eastern_digits_become_western_and_letters_are_flagged(server):
    reader = LocalModelBackend(server["url"])
    crop, mask = crop_with_ink()
    server["answer"] = "٠٥/٠٣/٢٠٢١"
    assert reader.recognize(crop, "num", "", mask, "line")["text"] == "05/03/2021"
    server["answer"] = "O5/03/2021"
    assert "letters" in reader.recognize(crop, "num", "", mask, "line")["warning"]


def test_token_probabilities_become_confidence(server):
    reader = LocalModelBackend(server["url"])
    crop, mask = crop_with_ink()
    assert reader.recognize(crop, "ara", "", mask)["confidence"] == 0.5       # no probabilities
    server["logprobs"] = [math.log(0.95), math.log(0.9)]
    high = reader.recognize(crop, "ara", "", mask)["confidence"]
    server["logprobs"] = [math.log(0.95), math.log(0.1)]
    low = reader.recognize(crop, "ara", "", mask)["confidence"]
    assert high > 0.85 > 0.5 > low


def test_a_refused_grammar_is_dropped_and_reading_continues(server):
    reader = LocalModelBackend(server["url"], grammar=True)
    server["reject_grammar"] = True
    server["answer"] = "2021"
    crop, mask = crop_with_ink()
    result = reader.recognize(crop, "num", "", mask, "comb")
    assert result["text"] == "2021" and reader.grammar is False
    sent = [("grammar" in r) for r in server["requests"]]
    assert sent == [True, False]


def test_second_reader_disagreement_is_flagged(server, second_server):
    server["answer"] = "سامي"
    reader = LocalModelBackend(server["url"], second=second_server["url"])
    assert reader.status() == "ready" and "second reader" in reader.label
    crop, mask = crop_with_ink()
    second_server["answer"] = "سامي"
    assert "warning" not in reader.recognize(crop, "ara", "", mask)
    second_server["answer"] = "كريم"
    result = reader.recognize(crop, "ara", "", mask)
    assert "كريم" in result["warning"] and result["confidence"] <= 0.2


def test_missing_second_reader_does_not_stop_the_first(server):
    reader = LocalModelBackend(server["url"], second="http://127.0.0.1:9")
    assert reader.status() == "ready" and reader.second is None


def test_review_flags_and_date_tidying_in_a_job(tmp_path, server):
    server["answer"] = "5/3/2021"
    path, _ = make_scan(tmp_path, "08", 1, share=1.0)
    job = process_files([path], tmp_path / "job", LocalModelBackend(server["url"]), allow_training=True)
    assert job["allow_training"] is True
    dates = [f for f in job["pages"][0]["fields"] if f["source"] == "ocr" and f["type"] == "date"]
    assert dates and all(f["value"] == "05/03/2021" and not f["doubtful"] for f in dates)
    server["answer"] = "33/33/2021"
    job = process_files([path], tmp_path / "job2", LocalModelBackend(server["url"]))
    assert job["allow_training"] is False
    dates = [f for f in job["pages"][0]["fields"] if f["source"] == "ocr" and f["type"] == "date"]
    assert dates and all(f["doubtful"] and "does not exist" in " ".join(f["issues"]) for f in dates)


def test_unconsented_jobs_are_not_exported_and_evaluation_runs(tmp_path, server, monkeypatch):
    import app as webapp
    import export_training_data as export
    server["answer"] = "سامي"
    path, _ = make_scan(tmp_path, "19", 1, share=1.0)
    for allowed, name in [(False, "a" * 16), (True, "b" * 16)]:
        directory = webapp.OUT.parent / "tmp_jobs" / name
        job = process_files([path], directory, LocalModelBackend(server["url"]),
                            job_id=name, allow_training=allowed)
        for field in job["pages"][0]["fields"]:
            if field["source"] == "ocr":
                field.update(reviewed=True)
        (directory / "result.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(export, "OUT", webapp.OUT.parent / "tmp_jobs")
    monkeypatch.setattr(export, "DATASET", tmp_path / "dataset")
    export.main()
    records = [json.loads(line) for line in (tmp_path / "dataset" / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    assert records and {r["job_id"] for r in records} == {"b" * 16}
    assert all((tmp_path / "dataset" / r["mask"]).is_file() and r["corrected"] is False for r in records)

    import compare_readers
    monkeypatch.setattr(compare_readers, "DATASET", tmp_path / "dataset")
    server["answer"] = "سامي"
    import io
    from contextlib import redirect_stdout
    output = io.StringIO()
    with redirect_stdout(output):
        compare_readers.main([f"ai={server['url']}#prep=sharp", "--limit", "6"])
    text = output.getvalue()
    assert "confirmed fields" in text and "folded" in text and "auto" in text
    import shutil
    shutil.rmtree(webapp.OUT.parent / "tmp_jobs", ignore_errors=True)
