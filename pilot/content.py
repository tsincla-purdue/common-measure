import json
import re
import subprocess
from collections import Counter
from copy import deepcopy
from pathlib import Path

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


def check_text(body, *, references=True):
    remaining = TOKEN.sub("", body)
    unmatched = MATH_DELIMITER.search(remaining)
    if unmatched:
        fragment = remaining[max(0, unmatched.start() - 24):unmatched.start() + 80]
        raise ValidationError(f"Use paired math delimiters near “{fragment.strip()}”.")
    if references and ("[[" in remaining or "]]" in remaining):
        raise ValidationError("Use paired reference delimiters such as [[chord-cauchy]].")
    for match in TOKEN.finditer(body):
        math = match[1] or match[2]
        if math and MATH_DELIMITER.search(math):
            raise ValidationError(f"Math delimiters cannot nest in “{math[:160]}”.")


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


PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")


def normalise_math(body):
    # Keep the existing display-math whitespace handling. An inline math token
    # containing a blank line should stay intact when the prose is split.
    def normalise(token):
        if token[1] is not None:
            return " ".join(token[0].split())
        if token[2] is not None:
            return PARAGRAPH_BREAK.sub(" ", token[0])
        return token[0]

    return TOKEN.sub(normalise, body)


def validate_math(document):
    batch = []
    total = 0
    for row in document:
        for token in TOKEN.finditer(normalise_math(row["body"])):
            if token[3]:
                continue
            display = token[1] is not None
            expression = token[1] if display else token[2]
            size = len(expression.encode("utf-8"))
            if size > 4096:
                raise ValidationError(f"{row['id']} has a math expression exceeding 4096 bytes: {expression[:80]}…")
            if len(batch) == 512 or total + size > 256 * 1024:
                validate_math_batch(batch)
                batch = []
                total = 0
            batch.append((row["id"], expression, display))
            total += size
    if batch:
        validate_math_batch(batch)


def validate_math_batch(batch):
    helper = Path(__file__).with_name("validate_math.cjs").resolve()
    expressions = [(expression, display) for _, expression, display in batch]
    try:
        result = subprocess.run(["node", "--max-old-space-size=96", str(helper)],
                                input=json.dumps(expressions, ensure_ascii=False).encode("utf-8"),
                                capture_output=True, timeout=5, check=True)
        error = json.loads(result.stdout)
        if error is None:
            return
        index = error["index"]
        reason = error["reason"]
        if type(index) is not int or not 0 <= index < len(batch) or not isinstance(reason, str):
            raise ValueError("Invalid math validator response")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        raise ValidationError("Math validation is unavailable. Check local Node.js and KaTeX, then try again.") from exc
    anchor, expression, display = batch[index]
    snippet = expression if len(expression) <= 160 else expression[:160] + "…"
    mode = "display" if display else "inline"
    raise ValidationError(f"{anchor} contains unrenderable {mode} math: {snippet}. {reason}")


def render_body(body, numbering=None, anchor_prefix=""):
    # Plain text is escaped. Math source stays text until the local KaTeX client typesets it.
    blocks = []
    body = normalise_math(body)
    for block in PARAGRAPH_BREAK.split(body):
        parts = []
        offset = 0
        for token in TOKEN.finditer(block):
            parts.append(format_html("{}", block[offset:token.start()]))
            if token[3]:
                if numbering is None:
                    parts.append(format_html("{}", token[0]))
                else:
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


def display_credits(credits):
    # The edition keeps individual records. Collapse identified repetitions only in the display.
    displayed = []
    identified = {}
    for credit in credits:
        citation = credit.get("citation")
        key = None
        if citation:
            key = (credit["role"], credit.get("account"), citation["artifact"], citation["number"])
        elif credit.get("account"):
            key = (credit["role"], credit["account"])
        if key is not None and key in identified:
            names = identified[key]["names"]
            if credit["name"] not in names:
                names.append(credit["name"])
            continue
        item = {**credit, "names": [credit["name"]]}
        displayed.append(item)
        if key is not None:
            identified[key] = item
    names = Counter(
        (credit["role"], alias) for credit in displayed if credit.get("account")
        for alias in credit["names"]
    )
    for credit in displayed:
        credit["show_account"] = credit.get("account") and any(
            names[(credit["role"], alias)] > 1 for alias in credit["names"]
        )
    return displayed


def presentation(document, preview=False, numbering=None):
    numbering = numbering if numbering is not None else labels(document)
    rows = deepcopy(document)
    previous = None
    for row in rows:
        row["display_credits"] = display_credits(row.get("credits", []))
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


def version_references(passage):
    """Yield recorded version references, with direct citations before credits."""
    for citation in passage.get("citations", []):
        yield citation, "citation"
    for credit in passage.get("credits", []):
        if citation := credit.get("citation"):
            yield citation, "fork" if credit.get("role") == "Upstream creator" else "credit"


def evidence_item(version, use):
    return {
        "artifact": str(version.artifact_id), "number": version.number,
        "version": version.pk, "use": use, "creators": version.creators,
        "citation": version.citation or version.title,
    }


def version_url(project, citation):
    return reverse("version", args=[project.pk, citation["artifact"], citation["number"]])
