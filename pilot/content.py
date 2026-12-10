import re
from collections import Counter
from copy import deepcopy

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe

KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
TOKEN = re.compile(r"\\\[(.+?)\\\]|\\\((.+?)\\\)|\[\[([a-z0-9-]+)\]\]", re.S)
MATH_DELIMITER = re.compile(r"\\[\[\]()]")
KINDS = [("prose", "Paragraph"), ("theorem", "Theorem"), ("lemma", "Lemma"),
         ("equation", "Equation"), ("notice", "Notice")]


def get_passage(document, key):
    return next((item for item in document if item["id"] == key), None)


def check_text(body):
    remaining = TOKEN.sub("", body)
    if MATH_DELIMITER.search(remaining) or "[[" in remaining or "]]" in remaining:
        raise ValidationError("Use paired math delimiters and references such as [[chord-cauchy]].")
    for match in TOKEN.finditer(body):
        math = match[1] or match[2]
        if math and MATH_DELIMITER.search(math):
            raise ValidationError("Math delimiters cannot nest.")


def labels(document):
    counts = Counter()
    result = {}
    for row in document:
        kind = row["kind"]
        if kind in {"theorem", "lemma", "equation"}:
            counts[kind] += 1
            result[row["id"]] = f"{kind.title()} {counts[kind]}"
        else:
            result[row["id"]] = row.get("title") or row["id"]
    return result


def validate(document):
    seen = set()
    for row in document:
        key = row["id"]
        if len(key) > 80 or not KEY.fullmatch(key) or key in seen:
            raise ValidationError(f"Invalid or duplicate passage anchor: {key}")
        seen.add(key)
    for row in document:
        check_text(row["body"])
        missing = {m[3] for m in TOKEN.finditer(row["body"]) if m[3]} - seen
        if missing:
            raise ValidationError(f"{row['id']} refers to missing anchors: {', '.join(sorted(missing))}.")


def render_body(body, numbering, anchor_prefix=""):
    # Plain text is escaped. Math source stays text until the local KaTeX client typesets it.
    blocks = []
    # Paragraph breaks within display math are whitespace, not block boundaries.
    body = TOKEN.sub(lambda token: " ".join(token[0].split()) if token[1] else token[0], body)
    for block in re.split(r"\n[ \t]*\n", body):
        parts = []
        offset = 0
        for token in TOKEN.finditer(block):
            parts.append(format_html("{}", block[offset:token.start()]))
            if token[3]:
                key = token[3]
                parts.append(format_html('<a href="#{}{}">{}</a>', anchor_prefix, key,
                                         numbering.get(key, key)))
            elif token[1] is not None:
                parts.append(format_html('<span class="display-math" data-math="display">{}</span>', token[1]))
            else:
                parts.append(format_html('<span data-math="inline">{}</span>', token[2]))
            offset = token.end()
        parts.append(format_html("{}", block[offset:]))
        blocks.append(format_html("<p>{}</p>", mark_safe("".join(parts))))
    return mark_safe("".join(blocks))


def presentation(document, preview=False, numbering=None):
    numbering = numbering if numbering is not None else labels(document)
    rows = deepcopy(document)
    previous = None
    for row in rows:
        row["label"] = numbering[row["id"]]
        row["new_section"] = row["section"] != previous
        row["html"] = render_body(row["body"], numbering, "preview-" if preview else "")
        previous = row["section"]
    return rows


def preserve_anchors(document, old_document):
    current = {r["id"] for r in document}
    return document + [
        {"id": r["id"], "kind": "notice", "title": r.get("title") or r["id"],
         "section": "Anchor notices", "body": "This passage is retired in this edition.",
         "citations": [], "credits": []}
        for r in old_document if r["id"] not in current
    ]


def evidence_item(version, use):
    return {
        "artifact": str(version.artifact_id), "number": version.number,
        "version": version.pk, "use": use, "creators": version.creators,
        "citation": version.citation or version.title,
    }


def version_url(project, citation):
    return reverse("version", args=[project.pk, citation["artifact"], citation["number"]])
