"""Regenerates the static presentation snapshots behind /app/?demo=1:

  frontend/app/demo_payload_falcon.json  ordinary keyless demo search, "Falcon Capital"
  frontend/app/demo_payload_sunak.json   one PEP node, true public facts only
  frontend/app/demo_payload_sanjay.json  an illustrative individual, deliberate no-match

Rerun after changing detectors, scoring or the payload shape, so the
presentation examples match what a live search would produce:

    python gen_demo_presets.py            # writes into frontend/app/
    python gen_demo_presets.py --out DIR  # writes somewhere else, e.g. to diff

Sunak and Sanjay regenerate byte-for-byte. Falcon carries the same nodes and
findings every run, but node order and the starting point of the circular-
ownership description follow Python's per-run hash seed (set iteration), so
expect a noisy diff there unless PYTHONHASHSEED is fixed.

Real people never go into sources/demo.py ("every name here is invented");
they live only in these frontend snapshots. For Rishi Sunak, only the true,
public, non-defamatory fact of PEP status is represented: never attach a
sanctions, crime or adverse-network finding to a real person, even in a demo.
"""
import argparse
import json
import os
import sys
from pathlib import Path

# Force keyless demo mode before config.py loads .env, so Falcon Capital
# comes from the synthetic network even on a machine with real keys.
os.environ["OPENSANCTIONS_API_KEY"] = ""
os.environ["OPENCORPORATES_API_TOKEN"] = ""

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import db  # noqa: E402
import keywords  # noqa: E402
from graph import build_graph, run_detectors, subgraph_json  # noqa: E402
from resolve import EntityStore  # noqa: E402
from schema import PERSON, Node  # noqa: E402
from search import run_search  # noqa: E402


def _query(name, entity_type, nationality=None, birth_date=None, jurisdiction=None):
    return {
        "name": name, "entity_type": entity_type, "nationality": nationality,
        "birth_date": birth_date, "reg_number": None, "jurisdiction": jurisdiction,
        "scope": "default",
    }


def falcon() -> dict:
    return run_search("Falcon Capital", entity_type="any", hops=3)


def sunak() -> dict:
    store = EntityStore()
    node = Node(id="demo:rishi-sunak", type=PERSON, name="Rishi Sunak",
                country="gb", birth_date="1980")
    node.sources.add("demo")
    node.risk_flags |= {"pep"}
    node.notes.append(
        "Recorded as a Politically Exposed Person: served as Prime Minister of "
        "the United Kingdom (2022–2024) and Chancellor of the Exchequer "
        "(2020–2022). PEP status reflects public office held, not any "
        "adverse finding."
    )
    store.add_node(node)
    graph = build_graph(store)
    payload = subgraph_json(graph, [node.id], hops=3,
                            findings=run_detectors(graph, [node.id]))
    payload.update({
        "query": _query("Rishi Sunak", "person", "gb", "1980"),
        "sources_used": ["demo"],
        "errors": [],
        "demo_mode": True,
        "matched": True,
        "adverse_media": {"manual_search": keywords.manual_search("Rishi Sunak", nationality="gb")},
    })
    return payload


def sanjay() -> dict:
    # A genuine "no results" outcome. sources_used names the live sources so
    # the banner reads "No match" rather than "No sources configured".
    return {
        "nodes": [], "edges": [], "roots": [], "findings": [], "ubos": [],
        "stats": {"node_count": 0, "edge_count": 0, "possible_matches": 0},
        "query": _query("Sanjay Ajay", "person", "in", "1980", "ae"),
        "sources_used": ["opensanctions", "opencorporates", "demo"],
        "errors": [],
        "demo_mode": True,
        "matched": False,
        "adverse_media": {"manual_search": keywords.manual_search("Sanjay Ajay", nationality="in")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(HERE / "frontend" / "app"))
    out = Path(parser.parse_args().out)
    out.mkdir(parents=True, exist_ok=True)
    db.init()
    for name, build in (("falcon", falcon), ("sunak", sunak), ("sanjay", sanjay)):
        path = out / f"demo_payload_{name}.json"
        path.write_text(json.dumps(build()), encoding="utf-8")
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
