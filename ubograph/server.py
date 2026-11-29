"""Flask server: static frontend + the /api endpoints it calls."""
import json
import re
import secrets
from functools import wraps

from flask import Flask, Response, jsonify, redirect, request, send_from_directory

import config
import db
import edd
import geocode
import goaml
import intake
import keywords
import package
import pdf as pdf_renderer
import reasons
import reference
import research
import risk_rating
from report import aca_briefing, build_report
from search import batch_screen, run_search, screen_name

app = Flask(__name__, static_folder="frontend", static_url_path="")
db.init()


# The public marketing site — landing.html plus its own fonts/CSS/JS — needs
# no login. Everything that can actually spend API quota or see case data
# (the /app workspace and every /api/* route) stays behind the gate below.
_PUBLIC_PATHS = {"/", "/healthz", "/landing.css", "/landing.js"}
_PUBLIC_PREFIXES = ("/fonts/",)


@app.before_request
def _require_password():
    """Gate the app workspace and API behind a password when APP_PASSWORD is
    set. The public landing page is exempt — it carries no data and calls no
    API, so it costs nothing to leave open; showing it is the point.

    A deployed instance searches on your API keys. Without this, anyone who
    finds the URL spends your OpenSanctions and OpenCorporates quota, and the
    first you know of it is a rate-limit error mid-demo. Unset locally, so
    development is unaffected.
    """
    if not config.APP_PASSWORD:
        return None
    if request.path in _PUBLIC_PATHS or request.path.startswith(_PUBLIC_PREFIXES):
        return None
    if request.path.startswith("/api/worker/"):
        return None  # the research worker authenticates with X-Worker-Token instead
    auth = request.authorization
    if auth and auth.username == config.APP_USERNAME and \
            secrets.compare_digest(auth.password or "", config.APP_PASSWORD):
        return None
    return Response(
        "Authentication required.", 401,
        {"WWW-Authenticate": 'Basic realm="Sanctions+"'},
    )


@app.get("/")
def landing():
    return send_from_directory(app.static_folder, "landing.html")


@app.get("/app")
def app_redirect():
    # index.html's asset tags are relative ("app.js", "styles.css"); without
    # the trailing slash the browser resolves those against "/", not "/app/",
    # and every asset 404s. Redirect once so the browser's base URL is right.
    return redirect("/app/")


@app.get("/app/")
def app_shell():
    return send_from_directory(app.static_folder, "app/index.html")


@app.get("/api/status")
def api_status():
    return jsonify(config.status())


@app.get("/api/search")
@app.post("/api/search")
def api_search():
    if request.method == "POST":
        params = request.get_json(silent=True) or {}
    else:
        params = request.args.to_dict()

    try:
        hops = max(1, min(4, int(params.get("hops") or 3)))
    except (TypeError, ValueError):
        hops = 3

    payload = run_search(
        name=params.get("name", ""),
        entity_type=params.get("entity_type") or "any",
        nationality=(params.get("nationality") or "").strip() or None,
        birth_date=(params.get("birth_date") or "").strip() or None,
        reg_number=(params.get("reg_number") or "").strip() or None,
        jurisdiction=(params.get("jurisdiction") or "").strip() or None,
        scope=params.get("scope") or "default",
        hops=hops,
    )
    if payload.get("error"):
        return jsonify(payload), 400
    db.log_activity("search", params.get("name", ""))
    return jsonify(payload)


@app.get("/api/reference")
def api_reference():
    """Country and jurisdiction lists for the form dropdowns."""
    return jsonify({
        "countries": reference.countries(),
        "jurisdictions": reference.jurisdictions(),
    })


@app.get("/api/risk_rating/options")
def api_risk_rating_options():
    """Dropdown option lists and weights for the client risk-rating panel."""
    return jsonify(risk_rating.options())


def _rate_from_request(body: dict) -> dict:
    """Every field taken straight from the request — no search, entity or
    screening result required. This is a standalone worksheet, not something
    derived from whoever might currently be selected in the app.
    """
    return risk_rating.rate(
        nationality=body.get("nationality"),
        country_of_birth=body.get("country_of_birth"),
        country_of_residence=body.get("country_of_residence"),
        business_work_location=body.get("business_work_location"),
        screening_outcome=body.get("screening_outcome"),
        employment_type=body.get("employment_type"),
        employment_industry=body.get("employment_industry"),
        mode_of_payment=body.get("mode_of_payment"),
        source_of_funds=body.get("source_of_funds"),
        subject_name=body.get("subject_name"),
        screening_reference=body.get("screening_reference"),
        compliance_notes=body.get("compliance_notes"),
        prepared_by=body.get("prepared_by"),
        review_status=body.get("review_status"),
    )


@app.post("/api/risk_rating")
def api_risk_rating():
    """Score a client against the risk-rating rubric from manual inputs alone —
    independent of any search, entity or PEP/sanctions screening result.
    """
    body = request.get_json(silent=True) or {}
    return jsonify(_rate_from_request(body))


@app.post("/api/geocode")
def api_geocode():
    """Turn a free-text address into coordinates plus a satellite-image URL
    and an OpenStreetMap link — free, keyless, for the address-entity report's
    satellite view. Geocoding failures return an empty result, not a 500;
    an address that doesn't resolve is common and not an application error.
    """
    body = request.get_json(silent=True) or {}
    address = body.get("address", "")
    try:
        hit = geocode.geocode(address)
    except geocode.GeocodeError as exc:
        return jsonify({"error": str(exc)}), 502
    if not hit:
        return jsonify({"found": False})
    return jsonify({
        "found": True,
        "lat": hit["lat"],
        "lon": hit["lon"],
        "display_name": hit["display_name"],
        "satellite_url": geocode.satellite_image_url(hit["lat"], hit["lon"]),
        "osm_url": geocode.osm_url(hit["lat"], hit["lon"]),
    })


@app.get("/api/adverse_media/keywords")
def api_adverse_media_keywords():
    """The default structured keyword taxonomy, grouped by category, so the
    UI can show it and let a screener edit it for one session."""
    return jsonify({
        "categories": keywords.CATEGORIES,
        "keywords": keywords.DEFAULT_KEYWORDS,
        "classifications": keywords.CLASSIFICATION_LABELS,
    })


@app.post("/api/adverse_media/manual_search")
def api_adverse_media_manual_search():
    """Build the reproducible Google query for a subject — needs no API key
    and no configuration at all."""
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    result = keywords.manual_search(
        name,
        aka=body.get("aka"),
        nationality=body.get("nationality"),
        associated_company=body.get("associated_company"),
        keywords=body.get("keywords"),
    )
    return jsonify(result)


@app.post("/api/adverse_media/review")
def api_adverse_media_review():
    """Save a screener's classification of their manual adverse-media
    search plus the overall decision — the audit trail a regulator expects
    behind a clearance. One new timestamped row per save, never an overwrite."""
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    classifications = body.get("classifications") or []
    for c in classifications:
        if c not in keywords.CLASSIFICATIONS:
            return jsonify({"error": f"unknown classification: {c}"}), 400
    overall = body.get("overall_decision") or keywords.overall_decision(classifications)
    review_id = db.save_adverse_media_review(
        name=name,
        query=body.get("query", ""),
        classifications=classifications,
        overall_decision=overall,
        rationale=body.get("rationale", ""),
        screened_by=body.get("screened_by", ""),
        case_ref=body.get("case_ref", ""),
    )
    return jsonify({"id": review_id, "overall_decision": overall})


@app.get("/api/adverse_media/review")
def api_adverse_media_review_get():
    """The latest saved review for a subject, so the UI can show what was
    already decided rather than presenting every finding as unreviewed again."""
    name = (request.args.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    review = db.latest_adverse_media_review(name)
    return jsonify(review or {})


@app.post("/api/risk_rating.pdf")
def api_risk_rating_pdf():
    """The Risk Assessment tab's worksheet as its own PDF — same manual inputs
    as /api/risk_rating, no payload or node_id, no dependency on any report.
    """
    body = request.get_json(silent=True) or {}
    rating = _rate_from_request(body)
    return app.response_class(
        pdf_renderer.render_risk_rating(rating),
        mimetype="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="SanctionsPlus_Client_Risk_Rating.pdf"'},
    )


SCREENING_DETAIL_FIELDS = (
    "alias", "nationality", "birth_date", "place_of_birth", "gender",
    "country_of_residence", "address", "passport_number", "national_id_number",
    "visa_number", "occupation", "employer", "position", "industry",
    "company_name", "registration_number", "country_of_registration",
    "company_address", "email", "phone", "website", "tax_id",
    "known_associates", "pep_indicator", "sanctions_reference", "notes",
)


@app.post("/api/screen")
def api_screen():
    """"Screen this name" — a quick, standalone sanctions/PEP lookup for the
    Risk Assessment tab. Returns the suggested screening-rubric outcome plus
    the raw matches behind it; the caller still picks the dropdown value.
    Accepts the full expanded identification form (see
    SCREENING_DETAIL_FIELDS) — every extra identifying field supplied
    narrows a live search and reduces false positives.
    """
    body = request.get_json(silent=True) or {}
    details = {field: body[field] for field in SCREENING_DETAIL_FIELDS if body.get(field)}
    result = screen_name(body.get("name", ""), body.get("entity_type") or "any", **details)
    if result.get("error"):
        return jsonify(result), 400
    return jsonify(result)


@app.post("/api/report")
def api_report():
    """Build a report from a result set the client already has."""
    body = request.get_json(silent=True) or {}
    payload, node_id = body.get("payload"), body.get("node_id")
    if not payload or not node_id:
        return jsonify({"error": "payload and node_id are required."}), 400
    report = build_report(payload, node_id)
    if report.get("error"):
        return jsonify(report), 404
    report["aca"] = aca_briefing(report)
    db.log_activity("report_viewed", report["subject"].get("name", ""))
    return jsonify(report)


@app.post("/api/report.pdf")
def api_report_pdf():
    """Same content as the on-screen report, plus the client risk rating if the
    caller has one in progress — set include_risk_rating and send the same
    fields /api/risk_rating takes (country_of_birth, employment_type, etc.)
    alongside payload/node_id, and the PDF gets a "Client risk rating"
    section; leave it unset and the PDF is unchanged. The automatic Risk
    Assessment section (overall rating, risk factors, recommended actions)
    is always included — pass an optional analyst_comments string to have it
    carry through into that section.
    """
    body = request.get_json(silent=True) or {}
    payload, node_id = body.get("payload"), body.get("node_id")
    if not payload or not node_id:
        return jsonify({"error": "payload and node_id are required."}), 400
    report = build_report(payload, node_id)
    if report.get("error"):
        return jsonify(report), 404
    rating = _rate_from_request(body) if body.get("include_risk_rating") else None
    name = re.sub(r"[^A-Za-z0-9]+", "_", report["subject"].get("name") or "report").strip("_")
    return app.response_class(
        pdf_renderer.render(report, risk_rating=rating, analyst_comments=body.get("analyst_comments")),
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="SanctionsPlus_{name}.pdf"'},
    )


@app.post("/api/download_all.zip")
def api_download_all():
    """One complete investigation package: the screening report (with its
    automatic Risk Assessment section and signature block), a standalone
    Risk Assessment PDF, the EDD checklist, an evidence/source list, and an
    audit trail extract — everything otherwise downloaded one at a time,
    zipped together. See package.build_zip.
    """
    body = request.get_json(silent=True) or {}
    payload, node_id = body.get("payload"), body.get("node_id")
    if not payload or not node_id:
        return jsonify({"error": "payload and node_id are required."}), 400
    report = build_report(payload, node_id)
    if report.get("error"):
        return jsonify(report), 404
    name = re.sub(r"[^A-Za-z0-9]+", "_", report["subject"].get("name") or "report").strip("_")
    db.log_activity("download_all", report["subject"].get("name", ""))
    return app.response_class(
        package.build_zip(report, analyst_comments=body.get("analyst_comments")),
        mimetype="application/zip",
        headers={"Content-Disposition": f'attachment; filename="SanctionsPlus_Investigation_Package_{name}.zip"'},
    )


@app.get("/api/export")
def api_export():
    """Same payload as /api/search, served as a downloadable file."""
    payload = run_search(
        name=request.args.get("name", ""),
        entity_type=request.args.get("entity_type") or "any",
        nationality=request.args.get("nationality") or None,
        birth_date=request.args.get("birth_date") or None,
        reg_number=request.args.get("reg_number") or None,
        jurisdiction=request.args.get("jurisdiction") or None,
    )
    body = json.dumps(payload, indent=2)
    filename = (payload.get("query", {}).get("name") or "sanctions-plus").replace(" ", "_")
    return app.response_class(
        body,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}.json"'},
    )


@app.post("/api/edd.pdf")
def api_edd_pdf():
    """The Enhanced Due Diligence checklist for one entity, as its own PDF."""
    body = request.get_json(silent=True) or {}
    payload, node_id = body.get("payload"), body.get("node_id")
    if not payload or not node_id:
        return jsonify({"error": "payload and node_id are required."}), 400
    report = build_report(payload, node_id)
    if report.get("error"):
        return jsonify(report), 404
    rows = edd.build_checklist(report)
    name = re.sub(r"[^A-Za-z0-9]+", "_", report["subject"].get("name") or "report").strip("_")
    db.log_activity("edd_checklist", report["subject"].get("name", ""))
    return app.response_class(
        pdf_renderer.render_edd_checklist(report, rows),
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="SanctionsPlus_EDD_{name}.pdf"'},
    )


@app.post("/api/mou.pdf")
def api_mou_pdf():
    """A resale MOU draft with the searched entity pre-filled as buyer or seller."""
    body = request.get_json(silent=True) or {}
    payload, node_id = body.get("payload"), body.get("node_id")
    if not payload or not node_id:
        return jsonify({"error": "payload and node_id are required."}), 400
    report = build_report(payload, node_id)
    if report.get("error"):
        return jsonify(report), 404
    role = body.get("role") if body.get("role") in ("seller", "purchaser") else "purchaser"
    name = re.sub(r"[^A-Za-z0-9]+", "_", report["subject"].get("name") or "report").strip("_")
    db.log_activity("mou_draft", report["subject"].get("name", ""))
    return app.response_class(
        pdf_renderer.render_mou_draft(report, role=role),
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="SanctionsPlus_MOU_{name}.pdf"'},
    )


@app.get("/api/reasons")
def api_reasons():
    """The "reason for reporting" reference library — a standard STR/SAR
    red-flag typology, searchable by code or keyword, for picking a
    recognised reason instead of writing one from scratch each time."""
    return jsonify({"source": reasons.source(), "reasons": reasons.list_reasons(request.args.get("q"))})


@app.post("/api/goaml.xml")
def api_goaml_xml():
    """A starting-point goAML XML draft for one entity — see goaml.py for the
    honest limits (not validated against the real goAML schema)."""
    body = request.get_json(silent=True) or {}
    payload, node_id = body.get("payload"), body.get("node_id")
    if not payload or not node_id:
        return jsonify({"error": "payload and node_id are required."}), 400
    report = build_report(payload, node_id)
    if report.get("error"):
        return jsonify(report), 404
    name = re.sub(r"[^A-Za-z0-9]+", "_", report["subject"].get("name") or "report").strip("_")
    db.log_activity("goaml_export", report["subject"].get("name", ""))
    return app.response_class(
        goaml.build_xml(
            report,
            reason=body.get("reason", ""),
            reason_code=body.get("reason_code"),
            report_type=body.get("report_type") or "STR",
        ),
        mimetype="application/xml",
        headers={"Content-Disposition": f'attachment; filename="SanctionsPlus_goAML_{name}.xml"'},
    )


@app.post("/api/goaml_match.xml")
def api_goaml_match_xml():
    """A goAML draft for a single screening hit from "Screen this name" — a
    Confirmed or Partial Name Match Report (CNMR/PNMR), separate from the
    full entity STR/SAR above. See goaml.build_match_xml for the UAE TFS
    5-day filing note this carries."""
    body = request.get_json(silent=True) or {}
    name, match = body.get("name"), body.get("match")
    if not name or not match:
        return jsonify({"error": "name and match are required."}), 400
    report_type = body.get("report_type") if body.get("report_type") in goaml.MATCH_REPORT_TYPES else "PNMR"
    filename = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
    db.log_activity(f"goaml_{report_type.lower()}", name)
    return app.response_class(
        goaml.build_match_xml(name, match, report_type=report_type),
        mimetype="application/xml",
        headers={"Content-Disposition": f'attachment; filename="SanctionsPlus_{report_type}_{filename}.xml"'},
    )


@app.post("/api/extract_document")
def api_extract_document():
    """Pull a counterparty name off an uploaded .pdf/.txt document (purchase
    order, onboarding form, invoice) so it can be screened without typing it
    in. Simple label-based text extraction — see intake.py — not an AI call."""
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded."}), 400
    upload = request.files["file"]
    try:
        text = intake.extract_text(upload.filename, upload.read())
    except Exception as exc:
        return jsonify({"error": f"Could not read that file: {exc}"[:240]}), 400
    result = intake.extract_counterparty(text)
    if not result["name"]:
        return jsonify({"error": "No name found in that document — add a labelled line "
                                  "such as \"Buyer: …\" or \"Counterparty: …\"."}), 422
    db.log_activity("document_scanned", result["name"])
    return jsonify(result)


@app.post("/api/batch_screen")
def api_batch_screen():
    """Screen a list of names in one pass. Accepts either a JSON body
    {"names": [...], "entity_type": "any"} or a multipart file upload under
    "file" — one name per line, or the first column of a CSV.
    """
    entity_type = (request.form.get("entity_type") or request.args.get("entity_type")
                   or "any")
    names = []
    if "file" in request.files:
        raw = request.files["file"].read().decode("utf-8", errors="ignore")
        for line in raw.splitlines():
            first_cell = line.split(",")[0].strip().strip('"')
            if first_cell and first_cell.lower() not in ("name", "names"):
                names.append(first_cell)
    else:
        body = request.get_json(silent=True) or {}
        names = body.get("names") or []
        entity_type = body.get("entity_type") or entity_type
    if not names:
        return jsonify({"error": "No names found — upload a CSV/text file or send {\"names\": [...]}."}), 400
    if len(names) > 200:
        return jsonify({"error": f"{len(names)} names is too many for one batch (limit 200) — "
                                  "split the list to stay within API rate limits."}), 400
    results = batch_screen(names, entity_type=entity_type)
    db.log_activity("batch_screen", f"{len(names)} names")
    return jsonify({"results": results})


@app.get("/api/batch_screen.csv")
def api_batch_screen_csv():
    """Same as /api/batch_screen but returns the results as a downloadable CSV
    — pass the names as repeated ?name=... query params (kept as GET so the
    browser can trigger a file download directly).
    """
    names = request.args.getlist("name")
    entity_type = request.args.get("entity_type") or "any"
    if not names:
        return jsonify({"error": "No names supplied."}), 400
    results = batch_screen(names, entity_type=entity_type)
    lines = ["name,matched,matched_name,type,risk_band,risk_score,flags,country"]
    for r in results:
        if r.get("error"):
            lines.append(f'"{r["name"]}",error,,,,,{r["error"]},')
        elif not r.get("matched"):
            lines.append(f'"{r["name"]}",false,,,,,,')
        else:
            flags = "|".join(r.get("flags") or [])
            lines.append(
                f'"{r["name"]}",true,"{r.get("matched_name", "")}",{r.get("type", "")},'
                f'{r.get("risk_band", "")},{r.get("risk_score", "")},"{flags}",{r.get("country", "")}'
            )
    db.log_activity("batch_screen_csv", f"{len(names)} names")
    return app.response_class(
        "\n".join(lines),
        mimetype="text/csv",
        headers={"Content-Disposition": 'attachment; filename="SanctionsPlus_batch_screening.csv"'},
    )


@app.post("/api/cases")
def api_cases_create():
    """Save the current result set + entity as a named case for later."""
    body = request.get_json(silent=True) or {}
    payload, node_id = body.get("payload"), body.get("node_id")
    name = (body.get("name") or "").strip()
    if not payload or not node_id or not name:
        return jsonify({"error": "name, payload and node_id are required."}), 400
    report = build_report(payload, node_id)
    node_name = report["subject"].get("name") if not report.get("error") else node_id
    case_id = db.save_case(name, node_id, node_name, payload, notes=body.get("notes", ""))
    return jsonify({"id": case_id})


@app.get("/api/cases")
def api_cases_list():
    return jsonify({"cases": db.list_cases()})


@app.get("/api/cases/<int:case_id>")
def api_cases_get(case_id):
    case = db.get_case(case_id)
    if not case:
        return jsonify({"error": "No such case."}), 404
    return jsonify(case)


@app.post("/api/cases/<int:case_id>/notes")
def api_cases_notes(case_id):
    body = request.get_json(silent=True) or {}
    if not db.update_case_notes(case_id, body.get("notes", "")):
        return jsonify({"error": "No such case."}), 404
    return jsonify({"ok": True})


@app.delete("/api/cases/<int:case_id>")
def api_cases_delete(case_id):
    if not db.delete_case(case_id):
        return jsonify({"error": "No such case."}), 404
    return jsonify({"ok": True})


@app.post("/api/watchlist")
def api_watchlist_add():
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "A name is required."}), 400
    watch_id = db.add_watch(
        name, entity_type=body.get("entity_type") or "any",
        nationality=body.get("nationality"), birth_date=body.get("birth_date"),
    )
    return jsonify({"id": watch_id})


@app.get("/api/watchlist")
def api_watchlist_list():
    return jsonify({"watches": db.list_watches()})


@app.delete("/api/watchlist/<int:watch_id>")
def api_watchlist_delete(watch_id):
    if not db.delete_watch(watch_id):
        return jsonify({"error": "No such watch."}), 404
    return jsonify({"ok": True})


def _check_watch(watch: dict) -> dict:
    payload = run_search(
        name=watch["name"], entity_type=watch["entity_type"],
        nationality=watch.get("nationality"), birth_date=watch.get("birth_date"), hops=1,
    )
    root = next((n for n in payload.get("nodes", []) if n.get("is_root")), None)
    new_flags = sorted(root.get("risk_flags") or []) if root else []
    new_band = root.get("risk_band") if root else None
    previous_flags = set(watch.get("last_flags") or [])
    newly_added = sorted(set(new_flags) - previous_flags)
    db.update_watch_result(watch["id"], new_flags, new_band)
    if newly_added:
        db.log_activity("watch_alert", f"{watch['name']}: new flag(s) {', '.join(newly_added)}")
    return {
        "id": watch["id"], "name": watch["name"], "matched": bool(root),
        "risk_band": new_band, "flags": new_flags, "new_flags": newly_added,
    }


@app.post("/api/watchlist/<int:watch_id>/check")
def api_watchlist_check(watch_id):
    watch = db.get_watch(watch_id)
    if not watch:
        return jsonify({"error": "No such watch."}), 404
    return jsonify(_check_watch(watch))


@app.post("/api/watchlist/check_all")
def api_watchlist_check_all():
    """Re-screen every saved watch in one call. There's no scheduler built
    into this app — Render's free tier has no cron — so "ongoing monitoring"
    means pointing an external scheduler (Render's own paid Cron Jobs, or a
    free service like cron-job.org) at this endpoint on whatever cadence
    makes sense, rather than it running itself.
    """
    results = [_check_watch(watch) for watch in db.list_watches()]
    return jsonify({"results": results})


@app.get("/api/activity")
def api_activity():
    return jsonify({"activity": db.recent_activity()})


# --------------------------------------------------------------------------
# Claude research worker. A Claude Code session (CLAUDE.md, worker.py) polls
# /api/worker/*; the app side queues jobs and merges results (research.py).
# --------------------------------------------------------------------------

_MAX_INPUT_BYTES = 10 * 1024 * 1024


def _worker_route(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not config.WORKER_TOKEN:
            return jsonify({"error": "Worker mode is off: WORKER_TOKEN is not set."}), 503
        if not secrets.compare_digest(request.headers.get("X-Worker-Token", ""), config.WORKER_TOKEN):
            return jsonify({"error": "Invalid or missing X-Worker-Token."}), 401
        research.touch_worker()
        return view(*args, **kwargs)
    return wrapper


def _public_job(job: dict) -> dict:
    """A job without its (possibly large) result, for lists and polling."""
    out = {k: v for k, v in job.items() if k != "result"}
    if job.get("result"):
        out["item_count"] = len(research.review_items(job["result"]))
    return out


@app.get("/api/worker/jobs")
@_worker_route
def api_worker_jobs():
    return jsonify({
        "jobs": [_public_job(j) for j in db.list_research_jobs(status="queued")],
        "settings": research.get_settings(),
        "rules": research.RULES,
    })


@app.post("/api/worker/jobs/<int:job_id>/claim")
@_worker_route
def api_worker_claim(job_id):
    if not db.claim_research_job(job_id):
        job = db.get_research_job(job_id)
        return jsonify({"error": f"Job #{job_id} is not queued"
                        + (f" (status: {job['status']})" if job else " (no such job)")}), 409
    job = db.get_research_job(job_id)
    return jsonify({**_public_job(job), "settings": research.get_settings(), "rules": research.RULES})


@app.get("/api/worker/jobs/<int:job_id>/input")
@_worker_route
def api_worker_input(job_id):
    upload = db.get_research_input(job_id)
    if not upload:
        return jsonify({"error": "This job has no uploaded document."}), 404
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", upload["name"])
    return app.response_class(upload["data"], mimetype=upload["mime"] or "application/octet-stream",
                              headers={"Content-Disposition": f'attachment; filename="{safe}"'})


@app.post("/api/worker/jobs/<int:job_id>/complete")
@_worker_route
def api_worker_complete(job_id):
    body = request.get_json(silent=True)
    result = body.get("result", body) if isinstance(body, dict) else body
    errors = research.validate_result(result)
    if errors:
        return jsonify({"error": "The result does not match the schema.", "problems": errors}), 422
    if not db.complete_research_job(job_id, result):
        return jsonify({"error": f"Job #{job_id} is not being researched; claim it first."}), 409
    return jsonify({"ok": True, "items_to_review": len(research.review_items(result))})


@app.post("/api/worker/jobs/<int:job_id>/fail")
@_worker_route
def api_worker_fail(job_id):
    reason = ((request.get_json(silent=True) or {}).get("reason") or "").strip()
    if not reason:
        return jsonify({"error": "A reason is required."}), 400
    if not db.fail_research_job(job_id, reason[:500]):
        return jsonify({"error": f"Job #{job_id} is not queued or being researched."}), 409
    return jsonify({"ok": True})


def _can_manage_token() -> bool:
    """Only on the machine itself, or behind the app password: the live site
    is public, and a leaked token lets anyone post research results."""
    return bool(config.APP_PASSWORD) or (
        not config.ON_RENDER and request.remote_addr in ("127.0.0.1", "::1"))


@app.get("/api/research/status")
def api_research_status():
    status = research.worker_status(bool(config.WORKER_TOKEN))
    jobs = db.list_research_jobs()
    status["queued"] = sum(1 for j in jobs if j["status"] == "queued")
    status["researching"] = sum(1 for j in jobs if j["status"] == "researching")
    return jsonify(status)


@app.get("/api/research/settings")
def api_research_settings():
    return jsonify({
        "settings": research.get_settings(),
        "source_options": [{"key": k, "label": label} for k, label in research.SOURCE_OPTIONS],
        "depths": list(research.DEPTHS),
        "token_configured": bool(config.WORKER_TOKEN),
        "can_manage_token": _can_manage_token(),
        "on_render": config.ON_RENDER,
        "rules": research.RULES,
    })


@app.post("/api/research/settings")
def api_research_settings_save():
    settings, error = research.clean_settings(request.get_json(silent=True) or {})
    if error:
        return jsonify({"error": error}), 400
    db.kv_set("research_settings", settings)
    db.log_activity("research_settings_saved", settings["depth"])
    return jsonify({"settings": settings})


@app.get("/api/research/token")
def api_research_token():
    if not _can_manage_token():
        return jsonify({"error": "The worker token can only be viewed on the machine running the app."}), 403
    return jsonify({"token": config.WORKER_TOKEN or None, "site_url": config.SITE_URL})


@app.post("/api/research/token/regenerate")
def api_research_token_regenerate():
    if config.ON_RENDER:
        return jsonify({"error": "On Render, set WORKER_TOKEN in the dashboard's Environment tab."}), 400
    if not _can_manage_token():
        return jsonify({"error": "The worker token can only be changed on the machine running the app."}), 403
    config.set_worker_token(secrets.token_urlsafe(32))
    db.log_activity("worker_token_regenerated", "")
    return jsonify({"token": config.WORKER_TOKEN})


@app.post("/api/research")
def api_research_create():
    """Queue a research job. JSON, or multipart with an optional "file" (the
    uploaded purchase order / onboarding document) the worker can download."""
    body = request.form.to_dict() if request.files or request.form else (request.get_json(silent=True) or {})
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "A name is required."}), 400
    settings = research.get_settings()
    depth = body.get("depth") if body.get("depth") in research.DEPTHS else settings["depth"]
    entity_type = body.get("entity_type") if body.get("entity_type") in ("person", "company") else "any"
    clean = lambda key: (str(body.get(key) or "").strip() or None)  # noqa: E731
    aliases = body.get("aliases") or []
    if isinstance(aliases, str):
        aliases = [a.strip() for a in aliases.split(",") if a.strip()]
    subject = {
        "name": name, "type": entity_type, "aliases": aliases,
        "birth_date": clean("birth_date"), "nationality": clean("nationality"),
        "country": clean("country") or clean("jurisdiction"),
        "identifiers": {k: v for k, v in {
            "registration_number": clean("reg_number"), "passport_number": clean("passport_number"),
            "national_id_number": clean("national_id_number"),
        }.items() if v},
    }
    upload = request.files.get("file")
    input_name = input_mime = input_blob = None
    if upload and upload.filename:
        input_blob = upload.read(_MAX_INPUT_BYTES + 1)
        if len(input_blob) > _MAX_INPUT_BYTES:
            return jsonify({"error": "That document is over 10 MB."}), 400
        input_name, input_mime = upload.filename, upload.mimetype
        try:
            subject["document_text"] = intake.extract_text(upload.filename, input_blob)[:20000]
        except Exception:
            subject["document_text"] = None
    try:
        hops = max(1, min(4, int(body.get("hops") or 3)))
    except (TypeError, ValueError):
        hops = 3
    query = {"name": name, "entity_type": entity_type, "nationality": clean("nationality"),
             "birth_date": clean("birth_date"), "reg_number": clean("reg_number"),
             "jurisdiction": clean("jurisdiction"), "hops": hops}
    case_id = int(body["case_id"]) if str(body.get("case_id") or "").isdigit() else None
    job_id = db.create_research_job(subject, query, depth=depth, case_id=case_id,
                                    input_name=input_name, input_mime=input_mime, input_blob=input_blob)
    return jsonify(_public_job(db.get_research_job(job_id)))


@app.get("/api/research")
def api_research_list():
    return jsonify({"jobs": [_public_job(j) for j in db.list_research_jobs()]})


@app.get("/api/research/<int:job_id>")
def api_research_get(job_id):
    job = db.get_research_job(job_id)
    if not job:
        return jsonify({"error": "No such research job."}), 404
    return jsonify(_public_job(job))


@app.post("/api/research/<int:job_id>/retry")
def api_research_retry(job_id):
    if not db.retry_research_job(job_id):
        return jsonify({"error": "Only a failed job can be retried."}), 409
    return jsonify(_public_job(db.get_research_job(job_id)))


@app.post("/api/research/<int:job_id>/review")
def api_research_review(job_id):
    body = request.get_json(silent=True) or {}
    job = db.get_research_job(job_id)
    if not job or job["status"] != "completed":
        return jsonify({"error": "Only a completed research job can be reviewed."}), 409
    decision, item_key = body.get("decision"), body.get("item_key")
    if decision not in research.DECISIONS:
        return jsonify({"error": "decision must be confirmed or dismissed."}), 400
    if not research.is_review_key(job["result"], item_key):
        return jsonify({"error": f"No finding {item_key!r} in this job."}), 400
    db.save_research_review(job_id, item_key, decision, (body.get("reviewer") or "").strip()[:120])
    return jsonify({"ok": True, "reviews": db.research_reviews(job_id)})


@app.route("/api/research/<int:job_id>/payload", methods=["GET", "POST"])
def api_research_payload(job_id):
    """The job's search re-run with the research merged in — the same payload
    shape as /api/search, so every view and document works on it unchanged."""
    job = db.get_research_job(job_id)
    if not job:
        return jsonify({"error": "No such research job."}), 404
    if job["status"] != "completed":
        return jsonify({"error": f"Research is {job['status']}, not completed."}), 409
    query = job["query"] or {}
    payload = run_search(
        name=query.get("name") or job["subject"].get("name", ""),
        entity_type=query.get("entity_type") or "any",
        nationality=query.get("nationality"), birth_date=query.get("birth_date"),
        reg_number=query.get("reg_number"), jurisdiction=query.get("jurisdiction"),
        hops=query.get("hops") or 3, research_job=job,
    )
    if payload.get("error"):
        return jsonify(payload), 400
    return jsonify(payload)


@app.get("/healthz")
def healthz():
    """Liveness probe for hosting platforms (and a cheap way to warm a cold start)."""
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    status = config.status()
    print("Sanctions+")
    print(f"  OpenSanctions : {'live' if status['opensanctions'] else 'off'}")
    print(f"  OpenCorporates: {'live' if status['opencorporates'] else 'off'}")
    print("  Adverse media : structured keyword search (always on, no key needed)")
    if status["demo_mode"]:
        print("  No keys found — serving synthetic demo data.")
    if config.ensure_worker_token():
        print("  Research worker: new WORKER_TOKEN saved to .env")
    print(f"  Research worker: {'ready for Claude' if config.WORKER_TOKEN else 'off (no WORKER_TOKEN)'}")
    print(f"\n  http://localhost:{config.PORT}\n")
    app.run(host="0.0.0.0", port=config.PORT, debug=False)
