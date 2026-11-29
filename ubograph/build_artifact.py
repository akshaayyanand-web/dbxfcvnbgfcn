"""Builds the Claude artifact version of the app into artifact_dist/.

The artifact runs the same frontend (frontend/app/*) inside claude.ai, with no
Python server behind it. artifact_src/shim.js answers the frontend's /api/*
calls from data.json, which this script precomputes by running the real
search, report and scoring code over the built-in sample network. So every
result the artifact shows is exactly what the real app returns for the same
sample search.

    python build_artifact.py        # writes artifact_dist/

Then, from a Claude Code session, publish artifact_dist/index.html as an
artifact with every other file in artifact_dist/ as a supporting file and
capabilities {"sample": {"images": true}}. Published copy:
https://claude.ai/artifact/DRjefFW1kd2C8dAq4rjy55

artifact_src/: shim.js (the stand-in server), claude.js (document reading
and report Q&A through the viewer's Claude account), overrides.css (hides
server-only features, adds the Claude panel and the phone layout).
"""
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

os.environ["OPENSANCTIONS_API_KEY"] = ""  # sample data only, before config loads .env
os.environ["OPENCORPORATES_API_TOKEN"] = ""

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import tempfile  # noqa: E402

import db  # noqa: E402

db._DB_PATH = Path(tempfile.mkdtemp()) / "build.db"  # never touch the workspace database
db.init()

import keywords  # noqa: E402
import reference  # noqa: E402
import risk_rating  # noqa: E402
from report import aca_briefing, build_report  # noqa: E402
import schema  # noqa: E402
from resolve import EntityStore  # noqa: E402
from search import run_search  # noqa: E402
from sources import demo  # noqa: E402

SRC = HERE / "artifact_src"
APP = HERE / "frontend" / "app"
OUT = HERE / "artifact_dist"


def _key(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (name or "").lower()).split())


def _sample_entities() -> list:
    store = EntityStore()
    demo.load(store)
    return [n for n in store.nodes.values() if n.type in ("person", "company")]


def build_data() -> dict:
    entities = _sample_entities()
    queries = {"Falcon Capital": "any"}
    queries.update({n.name: n.type for n in entities})

    payloads, reports, report_index = {}, {}, {}

    def add_reports(key: str, payload: dict) -> None:
        for node in payload.get("nodes", []):
            report = build_report(payload, node["id"])
            if report.get("error"):
                continue
            report["aca"] = aca_briefing(report)
            report["generated_at"] = "sample data"
            report["aca"]["generated_at"] = "sample data"
            # Per-search fields; shim.js puts the current search's back.
            report["query"] = None
            report["media"] = None
            blob = json.dumps(report, sort_keys=True)
            digest = hashlib.sha1(blob.encode()).hexdigest()[:12]
            reports.setdefault(digest, report)
            report_index[f"{key}|{node['id']}"] = digest

    for name, entity_type in queries.items():
        payload = run_search(name, entity_type=entity_type, hops=3)
        key = _key(name)
        payloads[key] = payload
        add_reports(key, payload)

    for preset in ("falcon", "sunak", "sanjay"):
        payload = json.loads((APP / f"demo_payload_{preset}.json").read_text(encoding="utf-8"))
        add_reports(_key(payload["query"]["name"]), payload)

    countries = reference.countries()
    country_info = {}
    for c in countries:
        code = c["code"]
        info = reference.country_risk(code) or {}
        country_info[code] = {
            "name": info.get("name") or reference.country_label(code),
            "score": info.get("band_score"),
            "marking": reference.fatf_marking(code),
            "bodies": reference.sanctioning_bodies(code),
        }

    rubric = risk_rating._rubric()
    screen = [
        {"name": n.name, "aliases": sorted(n.aliases), "type": n.type, "flags": sorted(n.risk_flags),
         "country": reference.country_label(n.country) if n.country else None,
         "fatf_marking": reference.fatf_marking(n.country) if n.country else None,
         "sanctioning_bodies": reference.sanctioning_bodies(n.country) if n.country else []}
        for n in entities
    ]
    keyword_clause = keywords.build_query("X")[len('"X" '):]
    return {
        "status": {"opensanctions": False, "opencorporates": False, "demo_mode": True},
        "reference": {"countries": countries, "jurisdictions": reference.jurisdictions()},
        "risk_options": risk_rating.options(),
        "rubric": {k: {row["label"]: row["score"] for row in rubric.get(k, [])}
                   for k in ("screening_outcome", "employment_type", "employment_industry",
                             "mode_of_payment", "source_of_funds")},
        "weights": rubric.get("weights", {}),
        "mitigation": risk_rating._MITIGATION,
        "rubric_source": rubric.get("source", ""),
        "countries": country_info,
        "payloads": payloads,
        "reports": reports,
        "report_index": report_index,
        "screen": screen,
        "keywords": {"clause": keyword_clause, "count": len(keywords.DEFAULT_KEYWORDS)},
        # The same name normalisation the resolver uses, for matching typed names.
        "company_suffixes": sorted(schema._COMPANY_SUFFIXES),
        "person_titles": sorted(schema._PERSON_TITLES),
    }


def patch_app_js(source: str) -> str:
    """The few spots where the artifact has to differ from the served app."""
    patched = source.replace(
        "const demoParam = new URLSearchParams(location.search).get('demo');",
        "const demoParam = window.artifactDemoParam ? window.artifactDemoParam()"
        " : new URLSearchParams(location.search).get('demo');",
    )
    if patched == source:
        raise SystemExit("app.js changed: could not find the demo-mode line to patch")
    return patched


def page_html(index_html: str, styles: str) -> str:
    body = re.search(r"<body>(.*)</body>", index_html, re.S).group(1)
    body = re.sub(r"<script[^>]*>.*?</script>", "", body, flags=re.S)  # scripts are re-added below
    body = body.replace('<a href="/" class="brand">', '<a href="#" class="brand">')
    styles = re.sub(r"@font-face\s*\{[^}]*\}\s*", "", styles)
    overrides = (SRC / "overrides.css").read_text(encoding="utf-8")
    return (
        "<title>Sanctions+</title>\n"
        '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600'
        '&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap">\n'
        f"<style>\n{styles}\n{overrides}\n</style>\n"
        f"{body}\n"
        '<script src="shim.js"></script>\n'
        '<script src="app.js"></script>\n'
        '<script src="claude.js"></script>\n'
    )


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    data = build_data()
    (OUT / "data.json").write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    (OUT / "app.js").write_text(patch_app_js((APP / "app.js").read_text(encoding="utf-8")), encoding="utf-8")
    for name in ("shim.js", "claude.js"):
        shutil.copy(SRC / name, OUT / name)
    for preset in ("falcon", "sunak", "sanjay"):
        shutil.copy(APP / f"demo_payload_{preset}.json", OUT / f"demo_payload_{preset}.json")
    (OUT / "index.html").write_text(page_html((APP / "index.html").read_text(encoding="utf-8"),
                                              (APP / "styles.css").read_text(encoding="utf-8")),
                                    encoding="utf-8")
    sizes = {p.name: p.stat().st_size for p in sorted(OUT.iterdir())}
    print(f"{len(data['payloads'])} searchable names, {len(data['reports'])} distinct reports "
          f"({len(data['report_index'])} entity views)")
    for name, size in sizes.items():
        print(f"  {name:28s} {size / 1024:8.1f} KB")


if __name__ == "__main__":
    main()
