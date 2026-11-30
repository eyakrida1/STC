"""Run with: python3 -m pytest -q"""

from __future__ import annotations

import io
import json
import random
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import app as webapp                                             # noqa: E402
from src import audit                                            # noqa: E402
from src.engine import blank_page, match_page                                # noqa: E402
from src.export import export_docx, export_filled_pdf, export_json   # noqa: E402
from src.formmaps import FORMS                                   # noqa: E402
from src.ocr_backends import HTTPBackend, build_backend, is_private_endpoint  # noqa: E402
from src.pipeline import process_files                           # noqa: E402
from src.validate import check_value                             # noqa: E402
from synthetic import fill_page, scan_effect                     # noqa: E402


def make_scan(tmp_path, form_id, number, turns=0, share=0.6):
    rng = random.Random(f"test-{form_id}-{number}")
    clean, truth = fill_page(form_id, number, rng, share)
    path = tmp_path / f"{form_id}_{number}.png"
    cv2.imwrite(str(path), scan_effect(clean, rng, turns))
    return path, truth


def test_field_maps_are_inside_their_pages():
    for form_id, form in FORMS.items():
        for page in form["pages"]:
            height, width = blank_page(form_id, page.number).shape
            for field in page.fields:
                quads = [o["quad"] for o in field["options"]] if field["kind"] == "checks" else field["segments"]
                for quad in quads:
                    for x, y in quad:
                        assert 0 <= x <= width / 2 and 0 <= y <= height / 2, (form_id, field["key"])


@pytest.mark.parametrize("form_id,number,turns", [("04", 1, 1), ("08", 2, 2), ("11", 1, 3), ("13", 1, 0)])
def test_page_is_recognised_and_fields_found(tmp_path, form_id, number, turns):
    path, truth = make_scan(tmp_path, form_id, number, turns)
    job = process_files([path], tmp_path / "job", build_backend("manual"))
    page = job["pages"][0]
    assert (page["form_id"], page["form_page"]) == (form_id, number)
    found = {f["key"] for f in page["fields"] if f["source"] != "empty"}
    assert len(found & set(truth)) >= 0.95 * len(truth)
    assert not found - set(truth)
    for field in page["fields"]:
        if field["kind"] == "checks" and field["key"] in truth:
            assert set(field["value"]) == set(truth[field["key"]])
        assert not field["reviewed"]


def test_blank_page_has_no_written_fields(tmp_path):
    path, _ = make_scan(tmp_path, "04", 2, share=0.0)
    job = process_files([path], tmp_path / "job", build_backend("manual"))
    assert all(f["source"] == "empty" for f in job["pages"][0]["fields"])


def test_unrelated_page_is_rejected():
    import numpy as np
    noise = np.random.default_rng(1).integers(0, 255, (3508, 2480), np.uint8)
    assert not match_page(noise)["recognised"]


def confirmed_job(tmp_path):
    path, truth = make_scan(tmp_path, "17", 1)
    job = process_files([path], tmp_path / "job", build_backend("manual"))
    for field in job["pages"][0]["fields"]:
        if field["key"] in truth:
            field.update(value=truth[field["key"]], reviewed=True)
    return job


def test_exports(tmp_path):
    job = confirmed_job(tmp_path)
    assert json.loads(export_json(job))["job_id"] == job["job_id"]
    assert export_docx(job)[:2] == b"PK"
    pdf = pymupdf.open(stream=export_filled_pdf(job), filetype="pdf")
    assert pdf.page_count == 1
    assert abs(pdf[0].rect.width - 595) < 2               # A4


def test_unconfirmed_values_stay_out_of_the_pdf(tmp_path):
    from src.export import render_page
    job = confirmed_job(tmp_path)
    page = job["pages"][0]
    for field in page["fields"]:
        field["reviewed"] = False
    image, _ = render_page(page)
    assert (cv2.cvtColor(__import__("numpy").array(image), cv2.COLOR_RGB2GRAY)
            == blank_page("17", 1)).all()


def test_validation():
    assert check_value({"type": "date"}, "٣/٤/٢٠١٥") == ("03/04/2015", [])
    assert check_value({"type": "date"}, "31/02/2015")[1]
    assert check_value({"type": "cin"}, "0123 4567") == ("01234567", [])
    assert check_value({"type": "phone"}, "12ab")[0] == "12ab"      # nothing silently removed


@pytest.mark.parametrize("url", ["http://127.0.0.1:8070/r", "http://localhost/r", "http://192.168.1.4/r",
                                 "http://172.20.0.2/r"])
def test_private_endpoints_allowed(url):
    assert is_private_endpoint(url)


@pytest.mark.parametrize("url", ["http://10.evil.example.com/r", "http://172.217.0.1/r", "https://127.0.0.1/r",
                                 "http://8.8.8.8/r", "http://127.0.0.1@evil.example/r", "http://0.0.0.0/r",
                                 "http://169.254.169.254/", ""])
def test_public_endpoints_refused(url):
    assert not is_private_endpoint(url)
    with pytest.raises(ValueError):
        HTTPBackend(url or "x")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "OUT", tmp_path / "out")
    monkeypatch.setattr(audit, "DB_PATH", tmp_path / "audit.sqlite")
    (tmp_path / "out").mkdir()
    return webapp.app.test_client()


def upload(client, tmp_path):
    path, truth = make_scan(tmp_path, "17", 1)
    response = client.post("/api/process", content_type="multipart/form-data",
                           data={"file": (io.BytesIO(path.read_bytes()), "scan.png"), "backend": "manual"})
    assert response.status_code == 302
    return response.headers["Location"].rsplit("/", 1)[1], truth


def test_review_flow(client, tmp_path):
    job_id, _ = upload(client, tmp_path)
    assert client.get(f"/review/{job_id}").status_code == 200
    assert client.get(f"/file/{job_id}/page-1.png").status_code == 200
    assert client.get(f"/file/{job_id}/crop/p1.full_name/0.png").status_code == 200
    url = f"/api/jobs/{job_id}/field"
    ok = client.post(url, json={"id": "p1.full_name", "value": "أمين", "reviewed": True})
    assert ok.status_code == 200 and ok.get_json()["field"]["reviewed"]
    assert client.post(url, json={"id": "p1.stability", "value": ["nope"]}).status_code == 400
    assert client.post(url, json={"id": "p1.stability", "value": ["هادئ", "قلق"]}).status_code == 400
    for fmt in ("json", "docx", "pdf"):
        assert client.get(f"/api/jobs/{job_id}/export/{fmt}").status_code == 200
    assert client.get("/api/database.sqlite").data.startswith(b"SQLite format 3")
    assert "scan.png" in client.get("/").get_data(as_text=True)
    assert client.delete(f"/api/jobs/{job_id}").status_code == 200
    assert client.get(f"/review/{job_id}").status_code == 404


def test_paths_cannot_escape(client, tmp_path):
    job_id, _ = upload(client, tmp_path)
    for url in ("/file/../app.py", "/file/%2e%2e/app.py", f"/file/{job_id}/result.json",
                f"/file/{job_id}/../../app.py", "/review/.."):
        assert client.get(url).status_code in (404, 405), url
    for url in ("/api/jobs/..", "/api/jobs/%2e%2e", "/api/jobs/."):
        assert client.delete(url).status_code in (404, 405), url
    assert (webapp.OUT / job_id).exists() and (ROOT / "app.py").exists()


def test_other_web_sites_are_refused(client, tmp_path):
    job_id, _ = upload(client, tmp_path)
    evil = {"Origin": "https://evil.example"}
    assert client.delete(f"/api/jobs/{job_id}", headers=evil).status_code == 403
    assert client.post("/api/process", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/", headers={"Host": "attacker.example"}).status_code == 403
    assert client.post(f"/api/jobs/{job_id}/field", data="{}", content_type="text/plain").status_code == 400


def test_bad_upload_is_cleaned_up(client):
    response = client.post("/api/process", content_type="multipart/form-data",
                           data={"file": (io.BytesIO(b"not an image"), "x.png")})
    assert response.status_code == 400
    assert not list(webapp.OUT.iterdir())


@pytest.mark.parametrize("form_id", ["20", "21"])
@pytest.mark.parametrize("turns", [0, 1, 2])
def test_table_only_page_follows_the_page_before_it(tmp_path, form_id, turns):
    first, _ = make_scan(tmp_path, form_id, 1)
    second, truth = make_scan(tmp_path, form_id, 2, turns, share=1.0)
    job = process_files([first, second], tmp_path / "job", build_backend("manual"))
    page = job["pages"][1]
    assert (page["form_id"], page["form_page"]) == (form_id, 2)
    assert {f["key"] for f in page["fields"] if f["source"] != "empty"} == set(truth)


def test_table_only_page_alone_is_not_guessed(tmp_path):
    path, _ = make_scan(tmp_path, "20", 2, share=0.0)
    job = process_files([path], tmp_path / "job", build_backend("manual"))
    assert not job["pages"][0]["recognised"]


@pytest.mark.parametrize("form_id,number", [("18", 3), ("19", 2), ("22", 3)])
def test_psychology_pages_are_recognised(tmp_path, form_id, number):
    path, truth = make_scan(tmp_path, form_id, number)
    job = process_files([path], tmp_path / "job", build_backend("manual"))
    page = job["pages"][0]
    assert (page["form_id"], page["form_page"]) == (form_id, number)
    found = {f["key"] for f in page["fields"] if f["source"] != "empty"}
    assert len(found & set(truth)) >= 0.95 * len(truth)
    assert not found - set(truth)


def test_tesseract_says_when_the_arabic_pack_is_missing(monkeypatch):
    from src import ocr_backends
    monkeypatch.delenv("TESSERACT_LANG", raising=False)
    monkeypatch.setattr(ocr_backends, "tesseract_languages", lambda: frozenset({"eng", "fra"}))
    result = ocr_backends.TesseractBackend().recognize(np.full((40, 200), 255, np.uint8))
    assert "Arabic language pack" in result["error"]


@pytest.fixture
def fake_model_server():
    """Stands in for llama-server: same addresses and answer shapes, no model."""
    seen = {"health": 200, "answer": "```\nسامي التجريبي ........\n```", "finish": "stop"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            if self.path == "/health":
                self.reply(seen["health"], {})
            else:
                self.reply(200, {"data": [{"id": "/models/nuqta-ocr-4b-Q4_K_M.gguf"}]})

        def do_POST(self):
            seen["request"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.reply(200, {"choices": [{"message": {"content": seen["answer"]},
                                          "finish_reason": seen["finish"]}]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    seen["url"] = f"http://127.0.0.1:{server.server_port}"
    yield seen
    server.shutdown()


def test_automatic_uses_the_ai_reader_when_it_runs(tmp_path, monkeypatch, fake_model_server):
    monkeypatch.setenv("OCR_VLM_URL", fake_model_server["url"])
    backend = build_backend("auto")
    assert backend.name == "ai"
    path, truth = make_scan(tmp_path, "19", 1, share=1.0)
    job = process_files([path], tmp_path / "job", backend)
    assert job["backend"] == "AI reader (nuqta-ocr-4b-Q4_K_M)"
    read = [f["value"] for f in job["pages"][0]["fields"] if f["source"] == "ocr"]
    assert len(read) == len(truth) and set(read) == {"سامي التجريبي"}
    request = fake_model_server["request"]
    image, text = request["messages"][0]["content"]
    assert image["image_url"]["url"].startswith("data:image/png;base64,")
    assert text["text"].startswith("Transcribe the Arabic text")
    assert request["temperature"] == 0


def test_ai_reader_flags_runaway_answers(monkeypatch, fake_model_server):
    from src.ocr_backends import LocalModelBackend
    fake_model_server["answer"] = "كلمة " * 200
    result = LocalModelBackend(fake_model_server["url"]).recognize(np.full((50, 200), 200, np.uint8))
    assert result["confidence"] < 0.3 and "unusually long" in result["warning"]


def test_ai_reader_not_ready_is_said_clearly(monkeypatch, fake_model_server):
    monkeypatch.setenv("OCR_VLM_URL", fake_model_server["url"])
    fake_model_server["health"] = 503
    with pytest.raises(ValueError, match="still loading"):
        build_backend("auto")
    monkeypatch.setenv("OCR_VLM_URL", "http://127.0.0.1:9")
    assert build_backend("auto").name != "ai"
    with pytest.raises(ValueError, match="not running"):
        build_backend("ai")


def test_ai_reader_refuses_outside_addresses():
    from src.ocr_backends import LocalModelBackend
    with pytest.raises(ValueError):
        LocalModelBackend("http://example.com:8080")
