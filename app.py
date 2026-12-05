"""Local review application for scanned Arabic/French forms.

Everything runs on this machine. The browser only talks to this Flask process;
no scan or field value is uploaded to an external service.
"""

from __future__ import annotations

import hmac
import io
import json
import logging
import os
import re
import secrets
import shutil
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import cv2

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.audit import database_bytes, init_db, log_event
from src.engine import IMAGE_TYPES, load_gray, rectify
from src.export import export_docx, export_filled_pdf, export_json
from src.formmaps import FORMS
from src.ocr_backends import LocalModelBackend, build_backend
from src.pipeline import new_job_id, process_files, write_job
from src.validate import check_value

LOOPBACK = {"127.0.0.1", "localhost", "::1"}
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
AUTH_ENABLED = os.environ.get("APP_AUTH", "0") == "1"
APP_USER = os.environ.get("APP_USER", "admin")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
WEAK_PASSWORDS = {"", "local-demo", "admin", "password"}

if AUTH_ENABLED and (APP_PASSWORD in WEAK_PASSWORDS or len(APP_PASSWORD) < 8):
    raise SystemExit("APP_AUTH=1 needs APP_PASSWORD of at least 8 characters.")

app = Flask(__name__)
app.secret_key = os.environ.get("APP_SECRET") or secrets.token_hex(32)
app.config.update(MAX_CONTENT_LENGTH=80 * 1024 * 1024,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict")
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
JOB_ID = re.compile(r"[0-9a-f]{16}")
job_lock = threading.Lock()
init_db()


def user() -> str:
    return session.get("user", "local") if AUTH_ENABLED else "local"


@app.before_request
def protect():
    # Without a password the app only answers to localhost names (stops DNS rebinding).
    if not AUTH_ENABLED and urlsplit(f"//{request.host}").hostname not in LOOPBACK:
        abort(403)
    # Another web site open in the same browser must not be able to post or delete.
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("Origin")
        if request.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"} or (
                origin and urlsplit(origin).netloc != request.host):
            abort(403)
    if AUTH_ENABLED and request.endpoint not in {"login", "static"} and not session.get("user"):
        return redirect(url_for("login"))
    return None


@app.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


@app.route("/login", methods=["GET", "POST"])
def login():
    if not AUTH_ENABLED:
        return redirect(url_for("index"))
    if request.method == "POST":
        name_ok = hmac.compare_digest(request.form.get("username", "").encode(), APP_USER.encode())
        password_ok = hmac.compare_digest(request.form.get("password", "").encode(), APP_PASSWORD.encode())
        if name_ok and password_ok:
            session.clear()
            session["user"] = APP_USER
            log_event(APP_USER, "login")
            return redirect(url_for("index"))
        time.sleep(1)                       # slow down password guessing
        flash("Incorrect username or password.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    log_event(user(), "logout")
    session.clear()
    return redirect(url_for("login"))


@app.route("/api/database.sqlite")
def download_database():
    payload = database_bytes()
    log_event(user(), "export_database")
    return send_file(io.BytesIO(payload), mimetype="application/x-sqlite3",
                     as_attachment=True, download_name="records.sqlite")


def job_directory(job_id: str) -> Path:
    """The only way a request is turned into a folder."""
    if not JOB_ID.fullmatch(job_id):
        abort(404)
    directory = OUT / job_id
    if not (directory / "result.json").is_file():
        abort(404)
    return directory


def read_job(job_id: str) -> dict:
    return json.loads((job_directory(job_id) / "result.json").read_text(encoding="utf-8"))


def job_summary(job: dict) -> dict:
    fields = [f for p in job["pages"] for f in p["fields"]]
    found = [f for f in fields if f["source"] != "empty"]
    forms = sorted({p["form_title"] for p in job["pages"]})
    return {"job_id": job["job_id"], "created": job["created"][:16].replace("T", " "),
            "files": ", ".join(job["source_files"]), "forms": "، ".join(forms),
            "pages": len(job["pages"]), "found": len(found),
            "waiting": sum(not f["reviewed"] for f in found),
            "doubtful": sum(f.get("doubtful", False) and not f["reviewed"] for f in found)}


@app.route("/")
def index():
    jobs = []
    for directory in OUT.iterdir():
        if JOB_ID.fullmatch(directory.name) and (directory / "result.json").is_file():
            try:
                jobs.append(job_summary(read_job(directory.name)))
            except (ValueError, KeyError, OSError):
                continue
    jobs.sort(key=lambda j: j["created"], reverse=True)
    reader = LocalModelBackend()
    return render_template("index.html", reader_status=reader.status(), reader_name=reader.model,
                           jobs=jobs, forms=FORMS.values(), auth_enabled=AUTH_ENABLED,
                           has_endpoint=bool(os.environ.get("OCR_ENDPOINT")))


@app.route("/api/process", methods=["POST"])
def api_process():
    uploads = [f for f in request.files.getlist("file") if f and f.filename]
    if not uploads:
        return jsonify({"error": "Choose a PDF or image first."}), 400
    form_id = request.form.get("template", "auto")
    if form_id != "auto" and form_id not in FORMS:
        return jsonify({"error": "Unknown form."}), 400
    job_id = new_job_id()
    directory = OUT / job_id
    (directory / "input").mkdir(parents=True)
    try:
        paths = []
        for number, upload in enumerate(uploads, 1):
            suffix = Path(upload.filename).suffix.lower()
            if suffix != ".pdf" and suffix not in IMAGE_TYPES:
                raise ValueError("Only PDF and image files are accepted.")
            stem = secure_filename(Path(upload.filename).stem)[:60] or "scan"
            path = directory / "input" / f"{number:02d}_{stem}{suffix}"
            upload.save(path)
            paths.append(path)
        backend = build_backend(request.form.get("backend", "auto")
                                if request.form.get("backend") in {"auto", "ai", "manual", "tesseract", "http"}
                                else "auto")
        process_files(paths, directory, backend, None if form_id == "auto" else form_id, job_id,
                      allow_training=request.form.get("allow_training") == "1")
    except ValueError as exc:
        shutil.rmtree(directory, ignore_errors=True)
        return jsonify({"error": str(exc)}), 400
    except Exception:                       # keep the UI usable on bad input
        logging.exception("processing failed")
        shutil.rmtree(directory, ignore_errors=True)
        return jsonify({"error": "This file could not be processed. Details are in the server log."}), 500
    log_event(user(), "process_scan", job_id)
    return redirect(url_for("review", job_id=job_id))


@app.route("/review/<job_id>")
def review(job_id: str):
    return render_template("review.html", job=read_job(job_id))


@app.route("/file/<job_id>/page-<int:number>.png")
def page_image(job_id: str, number: int):
    path = job_directory(job_id) / f"page-{number}.png"
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype="image/png")


@app.route("/file/<job_id>/crop/<field_id>/<int:index>.png")
def crop_image(job_id: str, field_id: str, index: int):
    """One field region cut from the aligned scan, so the reviewer can read it."""
    job = read_job(job_id)
    for page in job["pages"]:
        for field in page["fields"]:
            if field["id"] == field_id and 0 <= index < len(field["quads"]):
                image = load_gray(job_directory(job_id) / page["image"])
                ok, data = cv2.imencode(".png", rectify(image, field["quads"][index]))
                return send_file(io.BytesIO(data.tobytes()), mimetype="image/png")
    abort(404)


def clean_value(field: dict, value):
    """Accept only what this kind of field can hold. Returns (value, issues)."""
    if field["kind"] == "checks":
        if not isinstance(value, list) or any(v not in field["options"] for v in value):
            raise ValueError("Unknown option.")
        chosen = [o for o in field["options"] if o in value]
        if not field["multi"] and len(chosen) > 1:
            raise ValueError("Only one box can be selected for this field.")
        return chosen, []
    if not isinstance(value, str) or len(value) > 4000:
        raise ValueError("Invalid value.")
    if field["kind"] == "code":
        if value and value not in {o["value"] for o in field["options"]}:
            raise ValueError("Unknown option.")
        return value, []
    return check_value(field, value)


@app.route("/api/jobs/<job_id>/field", methods=["POST"])
def update_field(job_id: str):
    data = request.get_json(silent=True)          # requires a JSON content type
    if not isinstance(data, dict):
        return jsonify({"error": "Expected JSON."}), 400
    with job_lock:
        job = read_job(job_id)
        field = next((f for p in job["pages"] for f in p["fields"] if f["id"] == data.get("id")), None)
        if field is None:
            return jsonify({"error": "Unknown field"}), 404
        try:
            value, issues = clean_value(field, data.get("value"))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        reviewed = bool(data.get("reviewed", True))
        if value != field["value"]:
            field.setdefault("machine_value", field["value"])
            field["source"] = "administrator"
        field.update(value=value, issues=issues, reviewed=reviewed)
        write_job(job, job_directory(job_id))
    log_event(user(), "field_update", job_id, field["id"], "confirmed" if reviewed else "reopened")
    return jsonify({"ok": True, "field": field})


@app.route("/api/jobs/<job_id>/export/<fmt>")
def export(job_id: str, fmt: str):
    formats = {"json": ("application/json", "result.json", export_json),
               "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        "filled_form.docx", export_docx),
               "pdf": ("application/pdf", "filled_form.pdf", export_filled_pdf)}
    if fmt not in formats:
        return jsonify({"error": "Unknown format"}), 404
    mime, name, build = formats[fmt]
    try:
        payload = build(read_job(job_id))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    log_event(user(), f"export_{fmt}", job_id)
    return send_file(io.BytesIO(payload), mimetype=mime, as_attachment=True, download_name=name)


@app.route("/api/jobs/<job_id>", methods=["DELETE"])
def delete_job(job_id: str):
    with job_lock:
        shutil.rmtree(job_directory(job_id))
    log_event(user(), "delete_job", job_id)
    return jsonify({"ok": True})


if __name__ == "__main__":
    if HOST not in LOOPBACK and not AUTH_ENABLED:
        raise SystemExit("Refusing to listen on the network without a password. "
                         "Set APP_AUTH=1 and APP_PASSWORD, or leave HOST at 127.0.0.1.")
    app.run(host=HOST, port=PORT, debug=False)
