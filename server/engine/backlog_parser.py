"""
Reads the consolidated user-story workbook (docs/Drop1-Final Consolidated US 5.xlsx)
into three things the document generators need:

  1. A FEATURE REGISTER  — F1.x / SC_F2_x / topic name / increment / delivery
     status. This is the scope authority: it decides which features belong in a
     release note and which are explicitly deferred ("Planned in Drop2") or not
     user-facing at all ("Technical requirement").

  2. USER STORIES with their ACCEPTANCE CRITERIA — the business-rule ground
     truth. A generated "Functional description" that contradicts the
     acceptance criteria for its feature is wrong, so the criteria are indexed
     alongside their feature id and retrieved by id rather than by similarity.

  3. The CONFIGURATION ITEM list — what an airline can configure per
     deployment. This feeds the release-note template's
     "Configuration/Customization Options" heading directly.

The workbook is a hand-maintained spreadsheet, not an export, so everything
here tolerates ragged input: blank spacer rows, trailing spaces in sheet names,
merged title banners, and topic names written with underscores instead of
spaces ("Select_Offer").
"""
import os
import re
from typing import Any, Dict, List, Optional

import openpyxl

# Sheet names carry stray whitespace in the source workbook ("Drop1-Overview ").
OVERVIEW_SHEET = "drop1-overview"
USER_STORIES_SHEET = "user_stories"
CONFIG_SHEET = "config data"
# Detail sheets share a column layout; the second is explicitly out of scope.
DETAIL_SHEETS = {"drop1-us": "Drop1", "drop1(backlog)": "Backlog"}

_INCREMENT_BANNER_RE = re.compile(r"^Increment\s*(\d+)\s*-\s*Overview", re.I)
_FEATURE_ID_RE = re.compile(r"\bF\d+(?:\.\d+)?\b")
_AMADEUS_REF_RE = re.compile(r"\bSC_F\d+_\w+\b")

# A feature row is only in release-note scope when its remark column is empty.
# Anything else is a deferral or an internal item, and the distinction matters:
# writing up a Drop 2 feature as delivered is the worst failure this tool has.
_OUT_OF_SCOPE_MARKERS = ("planned in drop", "technical requirement")


def _clean(value: Any) -> str:
    """Normalise a cell into display text.

    Topic names in this workbook are written with underscores standing in for
    spaces ("Terms_&_Conditions/_Fare_Rules__31,_33"), so those collapse back
    to spaces. Identifiers must survive intact, though — "SC_F2_1" is a key
    the release notes are traced by, not a phrase — so they are exempt.
    """
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if _AMADEUS_REF_RE.fullmatch(text):
        return text
    # Only de-underscore short label-like cells; prose legitimately contains "_".
    if len(text) < 120 and "_" in text and " " not in text.replace("_", ""):
        text = text.replace("_", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip(" ,")


def _clean_prose(value: Any) -> str:
    """Normalise a multi-line cell, preserving its line structure."""
    if value is None:
        return ""
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in str(value).splitlines()]
    return "\n".join(ln for ln in lines if ln)


def split_feature_ref(raw: Any) -> Dict[str, str]:
    """Pull the ids out of a combined reference cell.

    Handles every form the workbook uses:
        "F1.1 - SC_F2_1"
        "F1.1 - SC_F2_1//Search Criteria_Offer Search"
        "F1.8 - SC_F2_8//Payment_methods"
    """
    text = "" if raw is None else str(raw)
    feature_match = _FEATURE_ID_RE.search(text)
    ref_match = _AMADEUS_REF_RE.search(text)
    topic = ""
    if "//" in text:
        topic = _clean(text.split("//", 1)[1])
    return {
        "feature_id": feature_match.group(0) if feature_match else "",
        "amadeus_ref": ref_match.group(0) if ref_match else "",
        "topic": topic,
    }


def _sheet(workbook, wanted: str):
    """Look a sheet up case- and whitespace-insensitively."""
    for name in workbook.sheetnames:
        if name.strip().lower() == wanted:
            return workbook[name]
    return None


def _rows(sheet) -> List[List[Any]]:
    return [list(r) for r in sheet.iter_rows(values_only=True)] if sheet else []


def _is_blank(row: List[Any]) -> bool:
    return not any(_clean(c) for c in row)


def _parse_overview(sheet) -> List[Dict[str, Any]]:
    """Read the feature register.

    The sheet stacks one block per increment, each introduced by a banner row
    ("Increment1- Overview") and a header row ("RFP | Amadeus | Topic"), so the
    current increment is tracked as the rows are walked.
    """
    features: List[Dict[str, Any]] = []
    increment = 1

    for row in _rows(sheet):
        if _is_blank(row):
            continue
        first = _clean(row[0])

        banner = _INCREMENT_BANNER_RE.match(first)
        if banner:
            increment = int(banner.group(1))
            continue
        if first.upper() == "RFP":  # column header
            continue
        if not _FEATURE_ID_RE.match(first):
            continue

        remark = _clean(row[3]) if len(row) > 3 else ""
        lowered = remark.lower()
        deferred = any(marker in lowered for marker in _OUT_OF_SCOPE_MARKERS)

        # An empty remark means "nothing special about this row", which reads
        # as delivered only within increment 1. Saying "Delivered" about an
        # increment-2 feature would be a factual error in a release note.
        if remark:
            status = remark
        elif increment == 1:
            status = "Delivered in Drop 1"
        else:
            status = f"Planned for Increment {increment}"

        features.append({
            "feature_id": first,
            "amadeus_ref": _clean(row[1]) if len(row) > 1 else "",
            "name": _clean(row[2]) if len(row) > 2 else "",
            "increment": increment,
            "status": status,
            # In scope for a release note only when it is increment 1 and
            # carries no deferral or internal-only remark.
            "in_scope": increment == 1 and not deferred,
            "deferred": deferred,
        })

    return features


def _parse_user_stories(sheet) -> List[Dict[str, Any]]:
    """Read the User_Stories sheet: the acceptance-criteria source of truth."""
    stories: List[Dict[str, Any]] = []
    rows = _rows(sheet)
    if not rows:
        return stories

    for row in rows[1:]:  # row 0 is the header
        if _is_blank(row):
            continue
        padded = list(row) + [None] * (7 - len(row))
        ref = split_feature_ref(padded[0])
        story_id = _clean(padded[1])
        summary = _clean_prose(padded[2])
        if not story_id and not summary:
            continue

        stories.append({
            "feature_id": ref["feature_id"],
            "amadeus_ref": ref["amadeus_ref"],
            "story_id": story_id,
            "summary": summary,
            "description": _clean_prose(padded[3]),
            "acceptance_criteria": _clean_prose(padded[4]),
            "feature": _clean(padded[5]),
            "remarks": _clean_prose(padded[6]),
            "scope": "Drop1",
            "sheet": "User_Stories",
        })

    return stories


def _parse_detail_sheet(sheet, scope: str) -> List[Dict[str, Any]]:
    """Read Drop1-US / Drop1(Backlog).

    Layout: Story ID | Increment | Title | UserStory | Business Value |
            Acceptance Criteria | Feature | Feedback on Uss
    """
    stories: List[Dict[str, Any]] = []
    rows = _rows(sheet)
    if not rows:
        return stories

    for row in rows[1:]:
        if _is_blank(row):
            continue
        padded = list(row) + [None] * (8 - len(row))
        story_id = _clean(padded[0])
        title = _clean_prose(padded[2])
        if not story_id and not title:
            continue
        ref = split_feature_ref(padded[6])

        stories.append({
            "feature_id": ref["feature_id"],
            "amadeus_ref": ref["amadeus_ref"],
            "story_id": story_id,
            "summary": title,
            "description": _clean_prose(padded[3]),
            "business_value": _clean_prose(padded[4]),
            "acceptance_criteria": _clean_prose(padded[5]),
            "feature": ref["topic"],
            "remarks": _clean_prose(padded[7]),
            "increment": _clean(padded[1]),
            "scope": scope,
            "sheet": sheet.title.strip(),
        })

    return stories


def _parse_config_items(sheet) -> tuple:
    """Read the Config Data sheet: what an airline can configure.

    Column 0 is a running number, column 1 the configuration name, and the
    remaining columns are one per airline (Finnair, Airline 2, ...). Trailing
    numbered-but-empty rows are placeholders and are skipped.

    Returns (items, airline_column_names). The airline columns are currently
    unfilled in the source workbook — the column headers are still what names
    the deployments, so they come from the header rather than from the values.
    """
    items: List[Dict[str, Any]] = []
    rows = _rows(sheet)
    if not rows:
        return items, []

    airlines = [_clean(c) for c in rows[0][2:]] if len(rows[0]) > 2 else []
    airlines = [a for a in airlines if a]

    for row in rows[1:]:
        padded = list(row) + [None] * (2 - len(row))
        name = _clean(padded[1])
        if not name:
            continue
        values = {}
        for i, airline in enumerate(airlines):
            if not airline:
                continue
            cell = _clean(row[2 + i]) if len(row) > 2 + i else ""
            if cell:
                values[airline] = cell
        items.append({
            "index": _clean(padded[0]),
            "name": name,
            "values": values,
        })

    return items, airlines


def parse_backlog(filepath: str) -> Dict[str, Any]:
    """Parse the whole workbook into a register dict.

    Returns { "features", "stories", "config_items", "airlines", "source_file" }.
    """
    workbook = openpyxl.load_workbook(filepath, data_only=True, read_only=True)
    try:
        features = _parse_overview(_sheet(workbook, OVERVIEW_SHEET))
        stories = _parse_user_stories(_sheet(workbook, USER_STORIES_SHEET))
        for wanted, scope in DETAIL_SHEETS.items():
            stories.extend(_parse_detail_sheet(_sheet(workbook, wanted), scope))
        config_items, airlines = _parse_config_items(_sheet(workbook, CONFIG_SHEET))
    finally:
        workbook.close()

    # Attach story counts so the feature picker can show how much material
    # backs each feature before a run is started.
    counts: Dict[str, int] = {}
    for story in stories:
        if story["feature_id"]:
            counts[story["feature_id"]] = counts.get(story["feature_id"], 0) + 1
    for feature in features:
        feature["story_count"] = counts.get(feature["feature_id"], 0)

    return {
        "features": features,
        "stories": stories,
        "config_items": config_items,
        "airlines": airlines,
        "source_file": os.path.basename(filepath),
    }


def stories_for_feature(register: Dict[str, Any], feature_id: str,
                        include_backlog: bool = False) -> List[Dict[str, Any]]:
    """Every story for one feature, newest-scope first.

    Backlog stories are excluded by default: they describe behaviour that does
    not exist yet, and documenting them as if it did is precisely the failure
    this register exists to prevent.
    """
    matches = [s for s in register["stories"] if s["feature_id"] == feature_id]
    if not include_backlog:
        matches = [s for s in matches if s.get("scope") != "Backlog"]
    return matches


def acceptance_criteria_for_feature(register: Dict[str, Any], feature_id: str) -> List[str]:
    """The de-duplicated acceptance criteria backing one feature."""
    seen, criteria = set(), []
    for story in stories_for_feature(register, feature_id):
        text = story.get("acceptance_criteria", "")
        for line in text.split("\n"):
            line = line.strip(" •-\t")
            if len(line) > 8 and line.lower() not in seen:
                seen.add(line.lower())
                criteria.append(line)
    return criteria


def find_feature(register: Dict[str, Any], feature_id: str) -> Optional[Dict[str, Any]]:
    """Look one feature up by id.

    A few ids appear in more than one increment — F1.8 is order creation in
    increment 1 and payment methods in increment 2 — so an in-scope row wins
    over a deferred one rather than whichever happens to be listed first.
    """
    matches = [f for f in register["features"] if f["feature_id"] == feature_id]
    if not matches:
        return None
    for feature in matches:
        if feature["in_scope"]:
            return feature
    return matches[0]


# ── Knowledge-base chunks ────────────────────────────────────────────────────
#
# Each row becomes its own chunk rather than being token-split: a user story is
# already the right size, and splitting one would separate its acceptance
# criteria from the behaviour they constrain.

def _chunk(text: str, chunk_id: str, source_file: str, position: int,
           **extra: Any) -> Dict[str, Any]:
    return {
        "chunk_id": chunk_id,
        "text": text,
        "source_file": source_file,
        "page_num": 1,
        "position": position,
        "char_start": 0,
        "char_end": len(text),
        "token_count": max(1, len(text.split())),
        **extra,
    }


def register_to_chunks(register: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Turn a parsed register into embeddable chunks carrying feature metadata."""
    source_file = register["source_file"]
    chunks: List[Dict[str, Any]] = []
    position = 0

    for feature in register["features"]:
        text = (
            f"Feature {feature['feature_id']} ({feature['amadeus_ref']}): {feature['name']}. "
            f"Increment {feature['increment']}. Delivery status: {feature['status']}."
        )
        # The increment belongs in the id: F1.8 is order creation in increment 1
        # and payment methods in increment 2, and keying on feature id alone
        # collides, silently dropping one. Losing the increment-2 row would lose
        # the fact that payment is deferred to Drop 2 — precisely the claim a
        # release note must never get wrong.
        chunks.append(_chunk(
            text,
            f"feature_{feature['feature_id']}_{feature['amadeus_ref']}_inc{feature['increment']}",
            source_file, position,
            doc_role="feature_register",
            heading_path=f"Feature register > {feature['name']}",
            feature_id=feature["feature_id"],
            amadeus_ref=feature["amadeus_ref"],
            feature_name=feature["name"],
            increment=feature["increment"],
            in_scope=feature["in_scope"],
        ))
        position += 1

    for story in register["stories"]:
        parts = [f"{story['story_id']}: {story['summary']}"]
        if story.get("description"):
            parts.append(f"User story: {story['description']}")
        if story.get("business_value"):
            parts.append(f"Business value: {story['business_value']}")
        if story.get("acceptance_criteria"):
            parts.append(f"Acceptance criteria: {story['acceptance_criteria']}")
        if story.get("remarks"):
            parts.append(f"Remarks: {story['remarks']}")
        text = "\n".join(parts)

        feature_label = story.get("feature") or story.get("feature_id") or "Unassigned"
        chunks.append(_chunk(
            text,
            f"story_{story['sheet']}_{story['story_id'] or position}".replace(" ", "_"),
            source_file, position,
            doc_role="backlog",
            heading_path=f"User stories > {feature_label} > {story['story_id']}",
            feature_id=story.get("feature_id", ""),
            amadeus_ref=story.get("amadeus_ref", ""),
            story_id=story.get("story_id", ""),
            feature_name=feature_label,
            scope=story.get("scope", ""),
        ))
        position += 1

    if register["config_items"]:
        names = [item["name"] for item in register["config_items"]]
        text = (
            "Airline-configurable items in the Nevio Service Center UI: "
            + "; ".join(names) + "."
        )
        chunks.append(_chunk(
            text, "config_items_summary", source_file, position,
            doc_role="config",
            heading_path="Configuration data > All configurable items",
        ))
        position += 1

        for item in register["config_items"]:
            detail = f"Configuration item {item['index']}: {item['name']}."
            for airline, value in item["values"].items():
                detail += f" {airline}: {value}."
            chunks.append(_chunk(
                detail, f"config_{item['index']}_{item['name'][:30]}".replace(" ", "_"),
                source_file, position,
                doc_role="config",
                heading_path=f"Configuration data > {item['name']}",
            ))
            position += 1

    return chunks
