"""Curated projections only. Raw notebook, index snippets and source text stay local."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from factory.index import SourceIndex
from factory.policy import Blocked, require
from factory.resources import source_text

from .store import ANCHOR, MANIFEST, Store, digest, encode, unpack

ROOT = Path(__file__).resolve().parents[2]
PINS = {
    "LINK": [
        "aksharamd/assessment/source_candidate.py",
        "f52db47d4b18448b23195c368f5f20068563ac4ddc310bf90538d7fc29e2a949",
    ],
    "V1": [
        "docs/evaluation/V1_CLAIMS_SUMMARY.md",
        "b02a48d5878c0c8b01a7cda306dc4a43e7f0d9b76b02b048e16edc40479477a1",
    ],
    "REPLAY": [
        "docs/conversion-fidelity/verification.md",
        "6709026150e1b666d0ff2bd78cc9bb787fe838a610aa928fc691c836280a3f8c",
    ],
    "OWNER": [
        "docs/research/USER_PROBE_PROTOCOL.md",
        "f84045f18491870e26d6adcfdd24ca5645206de3513884211384c351a1f79f59",
    ],
    "PARSER": [
        "aksharamd/parser_contract.py",
        "8b6cdbd3696bef01ba799c9e2a017beaa8dd36744bbb391374c03850be4db6bf",
    ],
    "SCORE": [
        "aksharamd/scoring/readiness.py",
        "b6dde3aa28a9b9169a6b199a7f7394be10ea3637507e2a5198ddd730d5e47fa4",
    ],
    "LEDGER": ["aksharamd/ledger.py", "7bb2ce3030d32195f87c5c769ce919618a0793893e7e1af6553c36dca8969c2c"],
    "CLAIMS": [
        "docs/evaluation-claims.md",
        "f27b8f93194bf66de3c2c27c3353c026aa441f678b015da234f0bb1d6dea193e",
    ],
    "EXTERNAL": [
        "docs/external-parser-contract.md",
        "c977e07ffa358a6760d12611859053d7b151cd8b9531d140bd781bb29e7cd75a",
    ],
    "TABLE": [
        "docs/conversion-fidelity/latex-table-case.md",
        "15b97ecf58015f473c216be470895149b950aef43712cd4efd0ca2c94e7a3d7a",
    ],
    "V2": [
        "docs/evaluation/V2_SOURCE_CANDIDATE_CONTRACT.md",
        "c8519630375e63a55c84738f366586ef030f9f45bc04edb38756cd1ff5ba3b17",
    ],
    "HUMAN": [
        "docs/conversion-fidelity/lookup-study.md",
        "10a3c8adf9888175009f62bd5e80f7d820667fde1f5476bd514d41db2e78969e",
    ],
}
# IDs resolve locally. Only the reviewed paraphrases and short reference IDs may travel.
PUBLIC = {
    "LINK": "Source assurance already has comparison and abstention. Verify row, period and unit links. Content checks cannot clear identity.",
    "V1": "Benchmark: historical text retention selected a best QA parser on 15/55 documents. Metrics differ by corpus. No validated selector or chance comparison.",
    "REPLAY": "Benchmark: 78 checks reported across four targeted replays, including eight table checks. No general or human performance estimate.",
    "OWNER": "Parser upgrade study design exists. Compare against strongest incumbent tests, diff and viewer. No demand evidence.",
    "PARSER": "External parser contract validates identity and hashes. A supplied identity cannot prove generation.",
    "SCORE": "Legacy readiness uses heuristic format deductions. Never interpret as calibrated confidence or semantic preservation.",
    "LEDGER": "Token ledger estimates post-cleaning changes. Review, reassembly and retry costs are still needed for savings.",
    "CLAIMS": "Evaluation claims must keep provisional results, exclusions and unmeasured outcomes visible.",
    "EXTERNAL": "External parser interchange supports vendor comparison. Compatibility cannot establish semantic accuracy.",
    "TABLE": "LaTeX failure retained language words outside the table and broke column headers. Familiar example only.",
    "V2": "Exploratory source-candidate signatures and provenance checks are separate. No scalar can clear meaning.",
    "HUMAN": "Human lookup protocol exists. No measured reader advantage in the protocol.",
}
# Summary, original identity. Never select superseded versions, even if ranked higher.
SUMMARY_PIN = "6cfa3235f05a0a842523dfb5bd477162de28452bb759f5eecff18cefa9ef56c7"


def projections(store: Store) -> dict:
    path = store.path.parent / "summaries-008.json"
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_size < 65536,
        "Verified local evidence summaries required",
    )
    raw = path.read_bytes()
    require(digest(raw) == SUMMARY_PIN, "Evidence summary digest mismatch")
    return json.loads(raw)


LABELS = """external parser provenance
source relationships
saved regression gate
upgrade review
text retention selector
pdf stitching
OCR automatic routing
cost ledger
readiness score
consensus audit
packaging representation
unicode cleaning
semantic chunks
retrieval deduplication
historical rankings
downstream AI human
spreadsheet formula
JSON fallback
Office slides
HTML notebooks equations
mail archives
image audio
MCP CLI watch
dependencies
conversion replay""".splitlines()
MAX_CONTEXT = 2600
MAX_SOURCES = 9


def catalog(store: Store, root: Path) -> dict:
    cards = {}
    for key, (path, sha) in PINS.items():
        text = source_text(root, path)
        require(
            text is not None and digest(text.replace("\r\n", "\n").encode()) == sha,
            f"Unverified repository source {key}. Restore the pinned version before consulting.",
        )
        cards[key] = dict(source=path, sha=sha, classification="public", summary=PUBLIC[key])
    docs = store.documents()
    if MANIFEST not in docs:
        return cards
    if digest(docs[MANIFEST].encode()) != ANCHOR:
        return cards
    expected = unpack(docs[MANIFEST].encode())

    def add(key, path, summary):
        require(digest(docs[path].encode()) == expected[path], "Historical summary binding changed")
        cards[key] = dict(source=path, sha=expected[path], classification="curated", summary=summary)

    for key, (path, summary) in projections(store).items():
        add(key, path, summary)
    path = "capability-review-008.md"
    for idx, label in enumerate(LABELS, 1):
        match = re.search(rf"^{idx:02} \| (RETAIN|IMPROVE|INVESTIGATE|REPLACE|REMOVE) \|", docs[path], re.M)
        if not match:
            raise Blocked("Incomplete capability register")
        add(
            f"CAP{idx:02}",
            path,
            f"{label}: {match[1]} for the assessed use only. Advisory disposition, no validation.",
        )
    return cards


def ranked(query: str, documents: dict[str, str]) -> list[dict]:
    """Use the existing FTS reader over a small, disposable, allowlisted projection."""
    if not re.search("[a-zA-Z0-9_]", query):
        return []
    with TemporaryDirectory(prefix="strategy-index-") as tmp:
        index = SourceIndex(ROOT, Path(tmp))
        with closing(sqlite3.connect(index.path)) as db, db:
            db.execute("CREATE VIRTUAL TABLE code USING fts5(path UNINDEXED,symbols,text)")
            db.execute("CREATE TABLE edges(source TEXT,target TEXT)")
            db.executemany("INSERT INTO code VALUES(?,?,?)", [(k, k, t) for k, t in documents.items()])
        return index.search(query, list(documents), limit=12)


def retrieve(store: Store, query: str) -> dict:
    cards = catalog(store, ROOT)
    terms = re.findall(r"[a-z0-9_]{3,}", query.lower())
    words = [
        w
        for w in terms
        if w not in "and the for with are our what from should this that how would existing aksharamd".split()
    ]
    hits = ranked(" ".join(words[-12:]), {k: v["summary"] for k, v in cards.items()})
    first: list[str] = []
    # Include contrasting evidence and scope restrictions alongside the matching signals.
    broad = any(w.startswith(("priorit", "objective", "direction", "roadmap", "strateg")) for w in terms)
    groups = [
        ("ocr", "CAP07 COST ECON"),
        ("spreadsheet formulas formula spreadsheets", "CAP17"),
        ("retrieval dedup", "CAP14"),
        ("office slides", "CAP19"),
        ("parser routing adaptive economic economics cost costs selection ocr", "ECON COST V1 LEDGER CAP07"),
        (
            "relationship relationships verification table tables source assurance omissions",
            "CELL TABLE LINK CAL SPAN",
        ),
        ("provenance replay reproducible custody", "AUDIT REPLAY PARSER"),
        ("readiness score", "SCORE CLAIMS CAP09"),
        ("customer commercial buyer demand upgrade", "CUST OWNER ALT"),
        ("human downstream utility usefulness", "VALUE HUMAN"),
    ]
    matched = [ids.split() for triggers, ids in groups if set(terms).intersection(triggers.split())]
    # A focused question gets its specific topic first. A cross-portfolio question keeps breadth.
    first.extend(group[0] for group in matched)
    if broad and len(matched) >= 3:
        first += ["DIR", "PORT", "CELL", "AUDIT", "ECON", "VALUE", "ALT", "REPLAY", "COST"]
    for group in matched:
        first += group[1:]
    if broad:
        first += ["DIR", "PORT", "CELL", "AUDIT", "ECON", "VALUE", "ALT", "REPLAY", "COST"]
    selected: dict[str, dict] = {}
    for key in dict.fromkeys(first + [h["path"] for h in hits]):
        if key not in cards or len(selected) >= MAX_SOURCES:
            continue
        tentative = {**selected, key: cards[key]}
        if len(encode(project(tentative)).encode()) <= MAX_CONTEXT:
            selected = tentative
    return selected


def project(cards: dict) -> dict:
    return {k: c["summary"] for k, c in cards.items()}


def references(cards: dict) -> str:
    return "\n".join(
        f"[{key}] {item['classification']} {item['source']} sha256:{item['sha'][:12]}"
        for key, item in cards.items()
    )


def search_repo(query: str) -> str:
    documents = {}
    for path, sha in PINS.values():
        text = source_text(ROOT, path)
        require(
            text is not None and digest(text.replace("\r\n", "\n").encode()) == sha, "Stale repository source"
        )
        if text is not None:
            documents[path] = text
    hits = ranked(query, documents)
    return (
        "\n".join(h["path"] + " | " + " ".join(h["excerpt"].split()) for h in hits[:5])
        or "No pinned source matched."
    )


def citation_check(answer: dict, cards: dict) -> None:
    refs = set(
        re.findall(r"\[([^\[\]]+)\]", " ".join(answer[k] for k in ("finding", "limitation", "next_step")))
    )
    require(refs.issubset(cards), "Unrecognized evidence reference")
    if cards:
        require(
            any(f"[{key}]" in answer["finding"] for key in cards),
            "Missing evidence reference in recommendation",
        )


def preview(cards: dict) -> str:
    return "\n".join(f"[{key}] {c['classification']}: {c['summary']}" for key, c in cards.items())
