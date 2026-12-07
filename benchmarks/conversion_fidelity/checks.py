"""Compare the delivered Markdown and JSON with the source fixture."""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

from markdown_it import MarkdownIt
from markdown_it.token import Token

from aksharamd.models.table import TableData

from . import latex_table_case, public_case
from . import usgs_case as usgs
from .fixture import HEADERS, TABLES, TEXT_LINES, table_bounds

PDF_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"})


@dataclass
class Entry:
    kind: str
    line_or_block: int
    text: str = ""
    level: int | None = None
    page: int | None = None
    caption: str | None = None
    rows: list[list[str]] = field(default_factory=list)
    header_rows: list[int] = field(default_factory=list)
    raw_widths: list[int] = field(default_factory=list)


def _normal(text: str) -> str:
    return " ".join(text.split())


def _markdown_text(token: Token) -> str:
    text = "".join(
        " " if child.type in ("softbreak", "hardbreak") else child.content
        for child in (token.children or [])
    )
    return _normal(text)


def _markdown_entries(text: str) -> list[Entry]:
    tokens = MarkdownIt().enable("table").parse(text)
    lines = text.splitlines()
    entries = []
    table = None
    in_header = False
    list_items: list[Entry] = []
    for index, token in enumerate(tokens):
        if token.type == "table_open" and token.map is not None:
            table = Entry("table", token.map[0] + 1)
            # This fixture has no literal pipes in cells. Detect surplus raw
            # cells that a Markdown renderer could silently drop.
            table.raw_widths = [
                line.strip().removeprefix("|").removesuffix("|").count("|") + 1
                for line in lines[token.map[0]:token.map[1]]
            ]
            entries.append(table)
        elif token.type == "table_close":
            table = None
        elif table is not None:
            if token.type in ("thead_open", "thead_close"):
                in_header = token.type == "thead_open"
            elif token.type == "tr_open":
                if in_header:
                    table.header_rows.append(len(table.rows))
                table.rows.append([])
            elif token.type == "inline":
                table.rows[-1].append(_markdown_text(token))
        elif token.type == "list_item_open" and token.map is not None:
            entry = Entry("list_item", token.map[0] + 1)
            list_items.append(entry)
            entries.append(entry)
        elif token.type == "list_item_close":
            list_items.pop()
        elif list_items:
            if token.type == "inline":
                item = list_items[-1]
                item.text = _normal(f"{item.text} {_markdown_text(token)}")
        elif token.type in ("heading_open", "paragraph_open") and token.map is not None:
            heading = token.type == "heading_open"
            entries.append(Entry(
                "heading" if heading else "paragraph",
                token.map[0] + 1,
                text=_markdown_text(tokens[index + 1]),
                level=int(token.tag[1:]) if heading else None,
            ))
    return entries


def _json_table_rows(table: TableData | None) -> list[list[str]]:
    if table is None:
        return []
    rows = [[""] * table.column_count for _ in range(table.row_count)]
    for cell in table.cells:
        rows[cell.row][cell.column] = _normal(cell.text)
    return rows


def _json_entries(text: str) -> list[Entry]:
    entries = []
    for index, block in enumerate(json.loads(text)["blocks"]):
        kind = block["type"]
        if kind == "page_break":
            continue
        if kind == "list":
            items = [item for item in _markdown_entries(block["content"]) if item.kind == "list_item"]
            if items:
                for item in items:
                    item.line_or_block = index
                    item.page = block.get("page")
                entries.extend(items)
                continue
        table = block.get("table_data")
        table_data = TableData.model_validate(table) if table is not None else None
        entries.append(Entry(
            kind,
            index,
            text=_normal(block["content"]) if kind != "table" else "",
            level=block.get("level"),
            page=block.get("page"),
            caption=table_data.caption if table_data is not None else None,
            rows=_json_table_rows(table_data),
            header_rows=table_data.header_rows if table_data is not None else [],
        ))
    return entries


def _check(
    name: str, dimension: str, file: str, source: list[dict], expected: object,
    observed: object, locations: list[int],
) -> dict:
    return {
        "id": name,
        "dimension": dimension,
        "artifact": file,
        "source": source,
        "expected": expected,
        "observed": observed,
        "candidate_locations": locations,
        "candidate_location_type": "markdown_line_1_based" if file.endswith(".md") else "json_block_index_0_based",
        "critical": True,
        "status": "verified" if expected == observed else "mismatch",
    }


def _checks(entries: list[Entry], artifact: str) -> list[dict]:
    text_sources = [
        (line.page, line.y, line.text) for line in TEXT_LINES
    ] + [
        (table.page, table.top - 13, table.caption) for table in TABLES
    ]
    text_sources.sort()
    text_entries = [entry for entry in entries if entry.text]
    checks = [_check(
        "text-and-reading-order", "text", artifact,
        [{"page": page, "y": y} for page, y, _ in text_sources],
        " ".join(text for _, _, text in text_sources),
        " ".join(entry.text for entry in text_entries),
        [entry.line_or_block for entry in text_entries],
    )]

    for line in TEXT_LINES:
        if line.level is None:
            continue
        candidates = [entry for entry in entries if entry.text == line.text]
        observed = [{"type": entry.kind, "level": entry.level} for entry in candidates]
        expected = [{"type": "heading", "level": line.level}]
        checks.append(_check(
            f"heading:{line.text}", "format", artifact, [{"page": line.page, "y": line.y}],
            expected, observed, [entry.line_or_block for entry in candidates],
        ))

    table_sources = [{"page": table.page, "bbox": table_bounds(table)} for table in TABLES]
    observed_tables = [entry for entry in entries if entry.kind == "table"]
    checks.append(_check(
        "separate-tables", "format", artifact, table_sources, len(TABLES), len(observed_tables),
        [entry.line_or_block for entry in observed_tables],
    ))
    for table, location in zip(TABLES, table_sources, strict=True):
        following = [
            entries[index + 1]
            for index, entry in enumerate(entries[:-1])
            if entry.text == table.caption and entries[index + 1].kind == "table"
        ]
        expected_rows = [list(row) for row in (HEADERS, *table.rows)]
        observed_rows = following[0].rows if len(following) == 1 else None
        candidate_locations = [entry.line_or_block for entry in following]
        checks.append(_check(
            f"table-header:{table.caption}", "format", artifact, [location], [0],
            following[0].header_rows if len(following) == 1 else None, candidate_locations,
        ))
        # The row/column positions carry the meaning of signs, units, and years.
        checks.append(_check(
            f"captioned-grid:{table.caption}", "meaningful_data", artifact, [location],
            {"caption": table.caption, "rows": expected_rows},
            {"caption": table.caption, "rows": observed_rows} if observed_rows is not None else None,
            candidate_locations,
        ))
        if artifact.endswith(".json"):
            checks.append(_check(
                f"table-page:{table.caption}", "format", artifact, [location], table.page,
                following[0].page if len(following) == 1 else None,
                candidate_locations,
            ))
        else:
            # Include the Markdown separator row in the source-backed width check.
            checks.append(_check(
                f"table-width:{table.caption}", "format", artifact, [location],
                [len(HEADERS)] * (len(expected_rows) + 1),
                following[0].raw_widths if len(following) == 1 else None,
                candidate_locations,
            ))
    return checks


def _public_checks(entries: list[Entry], artifact: str) -> list[dict]:
    text_entries = [entry for entry in entries if entry.text]
    offsets: list[int] = []
    cursor = 0
    parts = []
    for entry in text_entries:
        text = entry.text.translate(PDF_LIGATURES)
        offsets.append(cursor)
        parts.append(text)
        cursor += len(text) + 1
    full_text = " ".join(parts)
    checks = []
    ordered: list[tuple[int, str, int]] = []
    sources = []
    for anchor in public_case.ANCHORS:
        source = {"page": anchor.page, "bbox": anchor.bbox}
        sources.append(source)
        matches = list(re.finditer(re.escape(anchor.text), full_text))
        spans = [
            text_entries[
                bisect_right(offsets, match.start()) - 1 : bisect_right(offsets, match.end() - 1)
            ]
            for match in matches
        ]
        candidates = [span[0] for span in spans]
        locations = [entry.line_or_block for entry in candidates]
        ordered.extend(
            (match.start(), anchor.id, location)
            for match, location in zip(matches, locations, strict=True)
        )
        checks.append(_check(
            f"anchor:{anchor.id}", "text", artifact, [source],
            [anchor.text], [match.group() for match in matches], locations,
        ))
        if anchor.heading:
            observed = [
                {"type": entry.kind, "text": entry.text.translate(PDF_LIGATURES)} for entry in candidates
            ]
            checks.append(_check(
                f"heading:{anchor.id}", "format", artifact, [source],
                [{"type": "heading", "text": anchor.text}], observed, locations,
            ))
        if artifact.endswith(".json"):
            checks.append(_check(
                f"anchor-page:{anchor.id}", "format", artifact, [source],
                [[anchor.page]], [list(dict.fromkeys(entry.page for entry in span)) for span in spans],
                locations,
            ))
    ordered.sort()
    checks.append(_check(
        "anchor-reading-order", "text", artifact, sources,
        [anchor.id for anchor in public_case.ANCHORS], [anchor_id for _, anchor_id, _ in ordered],
        [location for _, _, location in ordered],
    ))
    return checks


def _notice_text(text: str) -> str:
    text = re.sub(r"</?(?:u|em|strong|b|i|sup|sub)>|\*{1,3}", "", text, flags=re.IGNORECASE)
    return _normal(text.translate(PDF_LIGATURES).translate(str.maketrans({"–": "-", "—": "-", "−": "-"})))


def _latex_table_checks(entries: list[Entry], artifact: str) -> list[dict]:
    spec = latex_table_case
    source = [spec.SOURCE_REGION]
    structured = artifact.endswith(".json")
    tables = [entry for entry in entries if entry.kind == "table"]
    associated = [
        (entry, entries[index - 1] if index else None)
        for index, entry in enumerate(entries)
        if entry.kind == "table" and (
            _notice_text(entry.caption or "") == spec.CAPTION
            or (
                index > 0 and _notice_text(entries[index - 1].text) == spec.CAPTION
                and (not structured or (entry.page is not None and entries[index - 1].page == entry.page))
            )
        )
    ]
    # Show a sole candidate's actual grid even if its caption relationship fails.
    table = associated[0][0] if len(associated) == 1 else tables[0] if len(tables) == 1 else None
    locations = [table.line_or_block] if table else []
    caption_locations = sorted({
        item.line_or_block
        for candidate, previous in associated
        for item in (candidate, previous)
        if item is not None
    })
    raw_headers = table.rows[0] if table and table.rows else []
    headers = [_notice_text(text) for text in raw_headers]
    if len(headers) > 2 and headers[2] == "Area (km2)":
        headers[2] = spec.HEADERS[2]
    checks = [
        _check(
            "latex-table-caption", "format", artifact, source, {"caption": spec.CAPTION, "associated_tables": 1},
            {"caption": spec.CAPTION if associated else None, "associated_tables": len(associated)},
            caption_locations,
        ),
        _check(
            "latex-table-header", "format", artifact, source, {"headers": list(spec.HEADERS), "header_rows": [0]},
            {"headers": headers, "header_rows": table.header_rows if table else []}, locations,
        ),
        _check(
            "latex-table-values", "meaningful_data", artifact, source, [list(row) for row in spec.ROWS],
            [[_notice_text(value) for value in row] for row in table.rows[1:]] if table else [], locations,
        ),
    ]
    checks[1]["candidate_header_text"] = raw_headers
    if structured:
        checks.append(_check(
            "latex-table-page", "format", artifact, source, spec.SOURCE_REGION["page"],
            table.page if table else None, locations,
        ))
    else:
        checks.append(_check(
            "latex-table-width", "format", artifact, source, [len(spec.HEADERS)] * (len(spec.ROWS) + 2),
            table.raw_widths if table else [], locations,
        ))
    if table is None and len(tables) > 1:
        for check in checks[1:]:
            check.update(status="unassessed", reason="Multiple candidate grids without a unique caption association.")
    return checks


def _usgs_checks(entries: list[Entry], artifact: str) -> list[dict]:
    text_entries = []
    parts = []
    offsets = []
    cursor = 0
    for entry in entries:
        text = _notice_text(entry.text)
        if text:
            offsets.append(cursor)
            text_entries.append(entry)
            parts.append(text)
            cursor += len(text) + 1
    full_text = " ".join(parts)
    checks = []

    def find(pattern: str, start: int = 0, end: int | None = None) -> list[re.Match[str]]:
        return list(re.compile(pattern, re.IGNORECASE).finditer(full_text, start, len(full_text) if end is None else end))

    def add(
        name: str, dimension: str, source: list[dict], expected: object, observed: object,
        matches: list[re.Match[str]], *, unassessed: str | None = None,
    ) -> None:
        locations = list(dict.fromkeys(
            text_entries[bisect_right(offsets, match.start()) - 1].line_or_block for match in matches
        ))
        check = _check(name, dimension, artifact, source, expected, observed, locations)
        check["cohort"] = {
            "FR-7": "summary-span", "FR-8": "contact-email", "FR-9": "contact-phone",
        }.get(name, "original-six")
        if unassessed is not None:
            check.update(status="unassessed", reason=unassessed)
        checks.append(check)

    start_marks = find(usgs.DOCKET)
    end_marks = find(usgs.DOC_ID)
    scoped = len(start_marks) == len(end_marks) == 1 and start_marks[0].end() < end_marks[0].start()
    if not scoped:
        for name, dimension, source in (
            ("FR-1", "format", [usgs.P1_NOTICE]),
            ("FR-2", "text", [usgs.P1_NOTICE, usgs.P2_DATES, usgs.P2_AGENDA, usgs.P2_DISCLOSURE, usgs.P2_NEIGHBOR]),
            ("FR-3", "text", [usgs.P2_AGENDA]),
            ("FR-4", "format", [usgs.P2_AGENDA]),
            ("FR-5", "meaningful_data", [usgs.P2_DATES]),
            ("FR-6", "meaningful_data", [usgs.P2_DATES, usgs.P2_NEIGHBOR]),
            ("FR-7", "text", [usgs.P1_SUMMARY]),
            ("FR-8", "meaningful_data", [usgs.P2_EMAIL]),
            ("FR-9", "meaningful_data", [usgs.P2_PHONE]),
        ):
            add(
                name, dimension, source, "unique USGS docket and document-number boundaries",
                {"dockets": len(start_marks), "document_numbers": len(end_marks)}, start_marks + end_marks,
                unassessed="Could not locate an unambiguous USGS notice.",
            )
        return checks

    start, end = start_marks[0].end(), end_marks[0].start()
    titles = find(re.escape(usgs.TITLE), start, end)
    summary = find(usgs.SUMMARY, start, end)
    dates = find(usgs.DATES, start, end)
    agenda = find(usgs.AGENDA, start, end)
    disclosure = find(usgs.DISCLOSURE, start, end)
    signature = find(usgs.SIGNATURE, start, end)
    neighbor = find(usgs.NEIGHBOR_TITLE, end_marks[0].end())

    title_roles = [
        text_entries[bisect_right(offsets, title.start()) - 1]
        for title in titles
    ]
    headings = [
        entry
        for entry in title_roles
        if entry.kind == "heading" and _notice_text(entry.text).casefold() == usgs.TITLE.casefold()
    ]
    title_fields = [
        [match.start() for match in matches]
        for matches in (titles, find(usgs.AGENCY, start, end), find(usgs.ACTION, start, end), summary)
    ]
    fields_ordered = all(len(matches) == 1 for matches in title_fields) and (
        [matches[0] for matches in title_fields] == sorted(matches[0] for matches in title_fields)
    )
    expected_title = {"heading": True, "followed_by_agency_action_summary": True}
    observed_title = {"heading": bool(headings), "followed_by_agency_action_summary": fields_ordered}
    if artifact.endswith(".json"):
        expected_title["heading_pages"] = [usgs.P1_NOTICE["page"]]
        observed_title["heading_pages"] = [heading.page for heading in headings]
    add(
        "FR-1", "format", [usgs.P1_NOTICE], expected_title, observed_title, titles,
        unassessed="More than one plausible title or opening section." if any(len(m) > 1 for m in title_fields) else None,
    )

    order = {
        "title": titles, "summary": summary, "dates": dates, "agenda": agenda,
        "disclosure": disclosure, "signature": signature, "document_number": end_marks, "neighbor": neighbor,
    }
    observed_order = sorted((match.start(), label, match) for label, matches in order.items() for match in matches)
    add(
        "FR-2", "text", [usgs.P1_NOTICE, usgs.P2_DATES, usgs.P2_AGENDA, usgs.P2_DISCLOSURE, usgs.P2_NEIGHBOR],
        list(order), [label for _, label, _ in observed_order], [match for _, _, match in observed_order],
        unassessed="More than one plausible reading-order anchor." if any(len(m) > 1 for m in order.values()) else None,
    )

    supplementary = find(usgs.SUPPLEMENTARY, start, end)
    public_scope = len(supplementary) == len(agenda) == 1 and supplementary[0].end() < agenda[0].start()
    public_sentence = (
        find(re.escape(usgs.OPEN_TO_PUBLIC), supplementary[0].end(), agenda[0].start()) if public_scope else []
    )
    add(
        "FR-3", "text", [usgs.P2_AGENDA], usgs.OPEN_TO_PUBLIC,
        usgs.OPEN_TO_PUBLIC if public_sentence else None, public_sentence,
        unassessed="Could not locate one supplementary information section before the agenda." if not public_scope else None,
    )

    access = find(usgs.ACCESSIBILITY, start, end)
    agenda_scope = len(agenda) == len(access) == 1 and agenda[0].end() < access[0].start()
    agenda_entries = [
        entry
        for entry, offset in zip(text_entries, offsets, strict=True)
        if agenda_scope and agenda[0].end() <= offset < access[0].start() and entry.kind == "list_item"
    ]
    expected_agenda = {"items": list(usgs.TOPICS)}
    observed_agenda = {"items": [_notice_text(entry.text).removeprefix("-").strip() for entry in agenda_entries]}
    if artifact.endswith(".json"):
        expected_agenda["pages"] = [usgs.P2_AGENDA["page"]] * len(usgs.TOPICS)
        observed_agenda["pages"] = [entry.page for entry in agenda_entries]
    add(
        "FR-4", "format", [usgs.P2_AGENDA], expected_agenda, observed_agenda, agenda + access,
        unassessed="Could not locate one agenda between its source labels." if not agenda_scope else None,
    )
    if agenda_scope:
        checks[-1]["candidate_locations"] = sorted({
            *checks[-1]["candidate_locations"], *(entry.line_or_block for entry in agenda_entries),
        })
        checks[-1]["topic_text_seen"] = [
            topic for topic in usgs.TOPICS if find(re.escape(topic), agenda[0].end(), access[0].start())
        ]

    addresses = find(usgs.ADDRESSES, start, end)
    dates_scope = len(dates) == len(addresses) == 1 and dates[0].end() < addresses[0].start()
    schedule = find(usgs.SCHEDULE, dates[0].end(), addresses[0].start()) if dates_scope else []
    date_count = len(find(usgs.DATED_DAY, dates[0].end(), addresses[0].start())) if dates_scope else 0
    windows = {"July 29, 2025": "noon to 3 p.m. EDT", "July 30, 2025": "noon to 3 p.m. EDT"}
    add(
        "FR-5", "meaningful_data", [usgs.P2_DATES], windows, windows if len(schedule) == 1 else None,
        schedule or dates, unassessed="Could not establish one schedule in the USGS DATES section."
        if not dates_scope or date_count > 2 else None,
    )
    if dates_scope:
        checks[-1]["candidate_schedule_text"] = full_text[dates[0].end():addresses[0].start()].strip()

    further = find(usgs.FURTHER_INFORMATION, addresses[0].end(), end) if len(addresses) == 1 else []
    # The contact label can recur later. Only its first occurrence closes ADDRESSES.
    target_deadline = find(usgs.DEADLINE, addresses[0].end(), further[0].start()) if further else []
    registration = find(usgs.REGISTRATION, addresses[0].end(), further[0].start()) if further else []
    neighbor_end = find(usgs.ADDRESSES, neighbor[0].end()) if len(neighbor) == 1 else []
    neighbor_dates = find(usgs.DATES, neighbor[0].end(), neighbor_end[0].start()) if neighbor_end else []
    neighbor_scope = len(neighbor_dates) == 1
    neighbor_deadline = (
        find(usgs.REPATRIATION_DATE, neighbor_dates[0].end(), neighbor_end[0].start()) if neighbor_scope else []
    )
    repatriation = find(usgs.REPATRIATION, neighbor_dates[0].end(), neighbor_end[0].start()) if neighbor_scope else []
    leakage = find(usgs.NEIGHBOR_DATE, start, end)
    add(
        "FR-6", "meaningful_data", [usgs.P2_DATES, usgs.P2_NEIGHBOR],
        {"registration_deadline": "July 24, 2025", "neighbor_repatriation_start": "August 11, 2025", "neighbor_date_in_usgs_notice": False},
        {
            "registration_deadline": "July 24, 2025" if len(target_deadline) == 1 else None,
            "neighbor_repatriation_start": "August 11, 2025" if len(neighbor_deadline) == 1 else None,
            "neighbor_date_in_usgs_notice": bool(leakage),
        },
        target_deadline + neighbor_deadline + leakage,
        unassessed="Could not distinguish the registration and repatriation sections."
        if not further or not neighbor_scope or len(registration) > 1 or len(repatriation) > 1 else None,
    )

    summary_scope = len(summary) == len(dates) == 1 and summary[0].end() < dates[0].start()
    summary_matches = []
    if summary_scope:
        summary_matches = list(re.compile(re.escape(usgs.SUMMARY_SPAN)).finditer(
            full_text, summary[0].end(), dates[0].start(),
        ))
    add(
        "FR-7", "text", [usgs.P1_SUMMARY], usgs.SUMMARY_SPAN,
        summary_matches[0].group() if len(summary_matches) == 1 else None,
        summary_matches or summary + dates,
        unassessed="Could not establish one target summary span between SUMMARY and DATES."
        if not summary_scope or len(summary_matches) > 1 else None,
    )
    if summary_scope:
        checks[-1]["candidate_summary_text"] = full_text[summary[0].end():dates[0].start()].strip()

    contacts = []
    if len(addresses) == len(supplementary) == 1 and addresses[0].end() < supplementary[0].start():
        contacts = find(usgs.CONTACT, addresses[0].end(), supplementary[0].start())
    contact_scope = len(contacts) == 1
    labels = find(usgs.EMAIL_LABEL, contacts[0].end(), supplementary[0].start()) if contact_scope else []
    token = re.match(r"[^\s;,]+", full_text[labels[0].end():supplementary[0].start()]) if len(labels) == 1 else None
    add(
        "FR-8", "meaningful_data", [usgs.P2_EMAIL], usgs.CONTACT_EMAIL,
        token.group().removesuffix(".") if token else None, labels or contacts,
        unassessed="Could not locate one USGS contact field or distinguish its email labels."
        if not contact_scope or len(labels) > 1 else None,
    )
    if contact_scope:
        checks[-1]["candidate_contact_text"] = full_text[contacts[0].end():supplementary[0].start()].strip()

    phone_labels = find(usgs.PHONE_LABEL, contacts[0].end(), supplementary[0].start()) if contact_scope else []
    phone = re.match(
        r"\([0-9]{3}\)\s+[0-9]{3}-\s*[0-9]{4}(?![0-9])",
        full_text[phone_labels[0].end():supplementary[0].start()],
    ) if len(phone_labels) == 1 else None
    add(
        "FR-9", "meaningful_data", [usgs.P2_PHONE], usgs.CONTACT_PHONE,
        phone.group() if phone else None, phone_labels or contacts,
        unassessed="Could not locate one USGS contact field or distinguish its telephone labels."
        if not contact_scope or len(phone_labels) > 1 else None,
    )
    return checks


CASE_CHECKS = {
    public_case.CASE_NAME: _public_checks,
    usgs.CASE_NAME: _usgs_checks,
    latex_table_case.CASE_NAME: _latex_table_checks,
}


def evaluate(
    markdown: Path, document: Path, *, case: str = "regional-operations",
) -> tuple[list[dict], list[dict]]:
    checks = []
    failures = []
    check = CASE_CHECKS.get(case, _checks)
    for path, parse in ((markdown, _markdown_entries), (document, _json_entries)):
        artifact = f"converted/{path.name}"
        try:
            checks.extend(check(parse(path.read_text(encoding="utf-8")), artifact))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            failures.append({
                "stage": "evaluate_export",
                "artifact": artifact,
                "type": type(exc).__name__,
                "message": str(exc),
            })
    return checks, failures
