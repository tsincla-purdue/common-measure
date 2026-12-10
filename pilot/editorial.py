from copy import deepcopy
from difflib import unified_diff

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import content
from .common import Stale, apply_error, conflict, ctx, event, name, require, reuse_ancestors, roles
from .forms import DecisionForm, EditForm, NewPassageForm, ProposalForm, ReasonForm, ReleaseForm, ReviewForm
from .models import Comment, Edition, Evidence, Project, Proposal, ProposalRevision, Release, Review, Version
from .reader import citations

OPEN = {"open", "changes"}
PREVIEW_SALT = "common-measure-edition-preview-v2"


def active(project, expected):
    live = Project.objects.select_related("current").get(pk=project.pk)
    if live.current_id != expected:
        raise Stale("The edition advanced. Compare the new live text and preview again.")
    return live


def proposal_for(project, key):
    return get_object_or_404(Proposal.objects.select_related("current", "author"), project=project, pk=key)


def locked_revision(proposal, expected):
    if proposal.status not in OPEN or proposal.current_id != expected:
        raise Stale("The proposal changed. Open its current revision and preview again.")


def pin(project, entries):
    result = []
    for selected, use in entries:
        pk = selected.pk if isinstance(selected, Version) else selected
        version = Version.objects.select_related("artifact").filter(
            artifact__project=project, pk=pk, hidden=False, artifact__hidden=False
        ).first()
        if not version:
            raise ValidationError("A supporting version is no longer available. Review the proposal or evidence before trying again.")
        result.append((version, use))
    return result


def save_edition(project, actor, document, summary, *, editor_name=None, **fields):
    content.validate(document)
    edition = Edition.objects.create(project=project, parent=project.current, document=document,
        editor=actor, editor_name=editor_name or name(actor), summary=summary, **fields)
    project.current = edition
    project.save(update_fields=["current"])
    return edition


def diff(before, after, first="Base", second="Proposed"):
    return "\n".join(unified_diff(before.splitlines(), after.splitlines(),
                                 fromfile=first, tofile=second, lineterm=""))


def with_body(document, anchor, replacement):
    updated = deepcopy(document)
    row = content.get_passage(updated, anchor)
    if not row or row["kind"] == "notice":
        raise ValidationError("The target passage has been retired.")
    row["body"] = replacement
    content.validate(updated)
    return updated


def update_credits(project, passage, pairs, actions):
    credits = list((passage or {}).get("credits", []))
    for version, use in pairs:
        upstream = reuse_ancestors(project, version) if use in {"quotation", "adaptation"} else []
        credits.append({"name": version.creators, "role": use.title(),
                        "citation": content.evidence_item(version, use)})
        for parent in upstream:
            credits.append({"name": parent.creators, "role": "Upstream creator",
                            "citation": content.evidence_item(parent, use)})
    return credits + actions


def preview_document(project, document):
    rows = content.presentation(document, preview=True)
    for row in rows:
        row["citations"] = citations(project, row.get("citations", []))
    return rows


def proposal_list(request, project):
    proposals = Proposal.objects.filter(project=project).select_related("current", "author").order_by("-pk")
    return render(request, "pilot/proposals.html", ctx(project, request, proposals=proposals, page_title="Proposals"))


def submit(request, project, anchor=None, proposal_id=None):
    require(project, request.user)
    proposal = proposal_for(project, proposal_id) if proposal_id else None
    if proposal and (proposal.author_id != request.user.pk or proposal.status not in OPEN):
        raise PermissionDenied
    current = proposal.current if proposal else None
    anchor = proposal.passage if proposal else anchor
    row = content.get_passage(project.current.document, anchor)
    if not row or row["kind"] == "notice":
        raise Http404
    initial = {"base": project.current_id, "expected": current.pk if current else 0,
               "replacement": current.replacement if current else row["body"],
               "explanation": current.explanation if current else ""}
    pinned = [(e.version_id, e.use) for e in current.evidence.all()] if current else []
    form = ProposalForm(request.POST or None, initial=initial, project=project, pinned=pinned)
    preview = None
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                live = active(project, data["base"])
                require(live, request.user)
                if proposal:
                    proposal = proposal_for(live, proposal.pk)
                    if proposal.author_id != request.user.pk:
                        raise PermissionDenied
                    locked_revision(proposal, data["expected"])
                document = with_body(live.current.document, anchor, data["replacement"])
                content.validate_math([content.get_passage(document, anchor)])
                pairs = pin(live, data["evidence"])
                if request.POST.get("operation") == "preview":
                    preview = preview_document(live, document)
                elif request.POST.get("operation") == "submit":
                    if not proposal:
                        proposal = Proposal.objects.create(project=live, author=request.user, passage=anchor)
                    revision = ProposalRevision.objects.create(proposal=proposal, base=live.current,
                        number=proposal.current.number + 1 if proposal.current else 1,
                        replacement=data["replacement"], explanation=data["explanation"],
                        author_name=name(request.user))
                    Evidence.objects.bulk_create([
                        Evidence(revision=revision, version=version, use=use) for version, use in pairs
                    ])
                    proposal.current = revision
                    proposal.status = "open"
                    proposal.save(update_fields=["current", "status"])
                    event(live, request.user, "proposal-submitted", proposal.pk, "",
                          proposal_revision=revision)
                    return redirect("proposal-revision", live.pk, proposal.pk, revision.number)
                else:
                    raise Http404
        except Stale as error:
            return conflict(request, project, str(error), request.path)
        except ValidationError as error:
            apply_error(form, error)
    return render(request, "pilot/edit_form.html", ctx(
        project, request, form=form, preview=preview, target=anchor, submit="Submit revision",
        page_title="Revise proposal" if proposal else "Suggest a change",
        back=reverse("reader", args=[project.pk]) + f"#{anchor}",
    ))


def proposal_view(request, project, proposal_id, number=None):
    proposal = proposal_for(project, proposal_id)
    revision = (get_object_or_404(ProposalRevision, proposal=proposal, number=number)
                if number is not None else proposal.current)
    original = content.get_passage(revision.base.document, proposal.passage)
    current = content.get_passage(project.current.document, proposal.passage)
    preview = preview_document(
        project, with_body(revision.base.document, proposal.passage, revision.replacement)
    )
    project_roles = roles(project, request.user)
    return render(request, "pilot/proposal.html", ctx(
        project, request, proposal=proposal, revision=revision, original=original,
        current=current, preview=preview, page_title=f"Proposal {proposal.pk}",
        delta=diff(original["body"], revision.replacement),
        live_delta=diff(original["body"], current["body"] if current else "", "Submitted base", "Live"),
        evidence=citations(project, [content.evidence_item(e.version, e.use)
                                    for e in revision.evidence.select_related("version")]),
        comments=Comment.objects.filter(revision=revision).order_by("created"),
        reviews=revision.reviews.order_by("created"),
        decisions=revision.event_set.filter(action__startswith="proposal-").order_by("created"),
        can_review=request.user.pk != proposal.author_id and bool(project_roles & {"editor", "reviewer"}),
        actionable=proposal.current_id == revision.pk and proposal.status in OPEN,
    ))


def review(request, project, proposal_id, number):
    require(project, request.user, "editor", "reviewer")
    proposal = proposal_for(project, proposal_id)
    revision = get_object_or_404(ProposalRevision, proposal=proposal, number=number)
    if request.user.pk == proposal.author_id:
        raise PermissionDenied
    form = ReviewForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            require(project, request.user, "editor", "reviewer")
            Review.objects.create(revision=revision, actor=request.user, name=name(request.user),
                                  **form.cleaned_data)
        return redirect("proposal-revision", project.pk, proposal.pk, revision.number)
    return render(request, "pilot/form.html", ctx(
        project, request, form=form, page_title=f"Review proposal {proposal.pk}, revision {number}",
        submit="Record review", reviewed=revision,
        back=reverse("proposal-revision", args=[project.pk, proposal.pk, revision.number]),
    ))


def withdraw(request, project, proposal_id):
    require(project, request.user)
    proposal = proposal_for(project, proposal_id)
    if proposal.author_id != request.user.pk:
        raise PermissionDenied
    form = ReasonForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                latest = proposal_for(project, proposal_id)
                locked_revision(latest, proposal.current_id)
                latest.status = "withdrawn"
                latest.save(update_fields=["status"])
                event(project, request.user, "proposal-withdrawn", latest.pk, form.cleaned_data["reason"],
                      proposal_revision=latest.current)
            return redirect("proposal", project.pk, proposal.pk)
        except Stale as error:
            return conflict(request, project, str(error))
    return render(request, "pilot/form.html", ctx(
        project, request, form=form, page_title="Withdraw proposal", submit="Withdraw proposal"
    ))


def token_for(request, project, mode, payload):
    return signing.dumps({"actor": request.user.pk, "project": project.pk, "mode": mode, **payload},
                         salt=PREVIEW_SALT, compress=True)


def read_token(request, project, mode):
    try:
        data = signing.loads(request.POST.get("preview_token", ""), salt=PREVIEW_SALT, max_age=3600)
    except signing.BadSignature as error:
        raise Stale("This preview expired or changed. Generate a fresh preview.") from error
    if (data["actor"], data["project"], data["mode"]) != (request.user.pk, project.pk, mode):
        raise PermissionDenied
    return data


def decide(request, project, proposal_id):
    require(project, request.user, "editor")
    proposal = proposal_for(project, proposal_id)
    initial = {"base": project.current_id, "expected": proposal.current_id, "action": "integrate"}
    confirm = request.method == "POST" and request.POST.get("operation") == "apply"
    form = DecisionForm(request.POST if request.method == "POST" and not confirm else None, initial=initial)
    preview = None
    token = None
    replacement_delta = ""
    data = None
    try:
        if confirm or (request.method == "POST" and form.is_valid()):
            data = read_token(request, project, f"proposal-{proposal_id}") if confirm else form.cleaned_data
            with transaction.atomic():
                live = active(project, data["base"])
                require(live, request.user, "editor")
                proposal = proposal_for(live, proposal_id)
                locked_revision(proposal, data["expected"])
                revision = proposal.current
                action = data["action"]
                if action != "integrate":
                    proposal.status = action
                    proposal.save(update_fields=["status"])
                    event(live, request.user, f"proposal-{action}", proposal.pk, data["reason"],
                          proposal_revision=revision)
                    return redirect("proposal", project.pk, proposal.pk)
                submitted = revision.replacement
                replacement = data["replacement"] or submitted
                document = with_body(live.current.document, proposal.passage, replacement)
                content.validate_math([content.get_passage(document, proposal.passage)])
                pairs = pin(live, [(e.version_id, e.use) for e in revision.evidence.all()])
                row = content.get_passage(document, proposal.passage)
                existing = {(c["version"], c["use"]): c for c in row.get("citations", [])}
                for version, use in pairs:
                    existing[(version.pk, use)] = content.evidence_item(version, use)
                row["citations"] = list(existing.values())
                editor_name = data["editor_name"] if confirm else name(request.user)
                actions = [{"name": revision.author_name, "role": "Proposed text", "account": proposal.author_id}]
                if replacement != submitted:
                    actions.append({"name": editor_name, "role": "Editorial rewrite", "account": request.user.pk})
                actions.append({"name": editor_name, "role": "Integrated by", "account": request.user.pk})
                row["credits"] = update_credits(live, row, pairs, actions)
                if confirm:
                    edition = save_edition(live, request.user, document, data["reason"],
                                           editor_name=editor_name, submitted=revision)
                    proposal.status = "integrated"
                    proposal.save(update_fields=["status"])
                    event(live, request.user, "proposal-integrated", proposal.pk, data["reason"],
                          edition=edition, proposal_revision=revision)
                    return redirect(reverse("reader", args=[project.pk]) + f"#{proposal.passage}")
                preview = preview_document(live, document)
                token = token_for(request, project, f"proposal-{proposal_id}", {**data, "editor_name": editor_name})
                replacement_delta = diff(submitted, replacement, "Submitted text", "Editorial rewrite")
    except Stale as error:
        changes = ""
        if data:
            expected = Edition.objects.filter(project=project, pk=data["base"]).first()
            latest = Project.objects.select_related("current").get(pk=project.pk).current
            if expected and latest.pk != expected.pk:
                before = content.get_passage(expected.document, proposal.passage) or {}
                after = content.get_passage(latest.document, proposal.passage) or {}
                changes = diff(before.get("body", ""), after.get("body", ""), "Preview base", "Live")
        return conflict(request, project, str(error), reverse("decide", args=[project.pk, proposal_id]),
                        changes=changes)
    except ValidationError as error:
        if confirm:
            return conflict(request, project, " ".join(error.messages),
                            reverse("decide", args=[project.pk, proposal_id]))
        apply_error(form, error)
    revision = proposal.current
    original = content.get_passage(revision.base.document, proposal.passage)
    live_row = content.get_passage(project.current.document, proposal.passage)
    return render(request, "pilot/decision.html", ctx(
        project, request, form=form, preview=preview, preview_token=token, proposal=proposal,
        revision=revision, target=proposal.passage, live_row=live_row,
        base_delta=diff(original["body"], live_row["body"] if live_row else "", "Submitted base", "Live"),
        delta=replacement_delta, page_title="Editorial decision",
    ))


def edit(request, project, anchor=None):
    require(project, request.user, "editor")
    old_doc = project.current.document
    row = content.get_passage(old_doc, anchor) if anchor else None
    if anchor and not row:
        raise Http404
    form_class = EditForm if row else NewPassageForm
    initial = {"base": project.current_id, "kind": "prose", "position": len(old_doc) + 1}
    if row:
        initial.update({k: row[k] for k in ("title", "section", "kind")})
        initial.update(replacement=row["body"], position=old_doc.index(row) + 1)
    pinned = [(c["version"], c["use"]) for c in row.get("citations", [])] if row else []
    form = form_class(request.POST or None, initial=initial, project=project, pinned=pinned)
    preview = None
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                live = active(project, data["base"])
                require(live, request.user, "editor")
                key = anchor or data["anchor"]
                document = deepcopy(live.current.document)
                previous = content.get_passage(document, key)
                if not anchor and previous:
                    raise ValidationError("This stable anchor is already in use.")
                if previous:
                    document.remove(previous)
                if data["position"] > len(document) + 1:
                    raise ValidationError("That position is beyond the end of the manuscript.")
                # Preserve a previously pinned restricted citation if it was not replaced.
                pairs = pin(live, data["evidence"])
                selected = {(version.pk, use): content.evidence_item(version, use) for version, use in pairs}
                if request.POST.get("keep_citations") == "1":
                    for citation in (previous or {}).get("citations", []):
                        selected.setdefault((citation["version"], citation["use"]), citation)
                actions = []
                if data["attribution"]:
                    actions.append({"name": data["attribution"], "role": "Additional credit"})
                actions.append({"name": name(request.user), "role": "Edited by", "account": request.user.pk})
                credits = update_credits(live, previous, pairs, actions)
                document.insert(data["position"] - 1, {
                    "id": key, "body": data["replacement"], "title": data["title"], "section": data["section"],
                    "kind": data["kind"], "credits": credits, "citations": list(selected.values()),
                })
                content.validate(document)
                content.validate_math([content.get_passage(document, key)])
                if request.POST.get("operation") == "preview":
                    preview = preview_document(live, document)
                elif request.POST.get("operation") == "submit":
                    edition = save_edition(live, request.user, document, data["summary"])
                    event(live, request.user, "edition-edit", key, data["summary"], edition=edition)
                    return redirect(reverse("reader", args=[project.pk]) + f"#{key}")
                else:
                    raise Http404
        except Stale as error:
            return conflict(request, project, str(error), request.path)
        except ValidationError as error:
            apply_error(form, error)
    return render(request, "pilot/edit_form.html", ctx(
        project, request, form=form, preview=preview, target=anchor, page_title="Edit passage" if row else "Add passage",
        submit="Save edition revision", preserve=bool(pinned),
        keep_citations=request.method == "GET" or request.POST.get("keep_citations") == "1",
    ))


def restore(request, project, edition_id):
    require(project, request.user, "editor")
    previous = get_object_or_404(Edition, project=project, pk=edition_id)
    anchor = request.GET.get("passage")
    historical_row = content.get_passage(previous.document, anchor) if anchor else None
    if anchor and not historical_row:
        raise Http404
    form = ReasonForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            expected = int(request.POST.get("base", "0"))
            with transaction.atomic():
                live = active(project, expected)
                require(live, request.user, "editor")
                if historical_row:
                    document = deepcopy([row for row in live.current.document if row["id"] != anchor])
                    document.insert(previous.document.index(historical_row), deepcopy(historical_row))
                else:
                    document = content.preserve_anchors(deepcopy(previous.document), live.current.document)
                edition = save_edition(live, request.user, document, form.cleaned_data["reason"], restored_from=previous)
                event(live, request.user, "passage-restored" if anchor else "edition-restored",
                      anchor or previous.pk, form.cleaned_data["reason"], edition=edition)
            live_url = reverse("reader", args=[project.pk])
            return redirect(f"{live_url}#{anchor}" if anchor else live_url)
        except (Stale, ValueError):
            return conflict(request, project, "The live edition advanced. Review the restore again.",
                            request.get_full_path())
        except ValidationError as error:
            apply_error(form, error)
    return render(request, "pilot/form.html", ctx(
        project, request, form=form, base=project.current_id,
        page_title=f"Restore {anchor} from edition {previous.pk}" if anchor else f"Restore edition {previous.pk}",
        submit="Create restored revision",
        back=reverse("historical", args=[project.pk, previous.pk]) + (f"#{anchor}" if anchor else ""),
    ))


def release(request, project):
    require(project, request.user, "editor")
    form = ReleaseForm(request.POST or None, initial={"base": project.current_id})
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                live = active(project, data["base"])
                require(live, request.user, "editor")
                document = live.current.document
                content.validate(document)
                content.validate_math(document)
                tag = data["tag"]
                if Release.objects.filter(project=live, tag=tag).exists():
                    raise ValidationError("That release identifier is already in use.")
                numbering = content.labels(document)
                source_versions = {}
                for row in document:
                    linked = row.get("citations", []) + [
                        credit["citation"] for credit in row.get("credits", []) if credit.get("citation")
                    ]
                    for citation in linked:
                        source_versions[citation["version"]] = {
                            key: citation[key] for key in ("version", "artifact", "number", "citation")
                        }
                manifest = {
                    "schema": "common-measure/release-1", "project": live.pk, "title": live.title,
                    "release": tag, "edition": live.current_id, "releasing_editor": name(request.user),
                    "edition_editor": live.current.editor_name, "numbering": numbering,
                    "passages": document,
                    "source_versions": [source_versions[key] for key in sorted(source_versions)],
                    "references": {
                        row["id"]: {m[3]: numbering[m[3]] for m in content.TOKEN.finditer(row["body"]) if m[3]}
                        for row in document
                    },
                    "citation": f"{live.title}. {settings.PLATFORM_NAME}, local edition {tag}.",
                }
                manifest["released_at"] = timezone.now().isoformat()
                item = Release.objects.create(project=live, edition=live.current, tag=tag,
                                              manifest=manifest, editor=request.user)
                event(live, request.user, "release", tag, "", edition=live.current)
                return redirect("released", project.pk, item.tag)
        except Stale as error:
            return conflict(request, project, str(error), request.path)
        except ValidationError as error:
            apply_error(form, error)
    return render(request, "pilot/edit_form.html", ctx(
        project, request, form=form, page_title="Preview and release",
        preview=preview_document(project, project.current.document),
        submit="Publish local release", release_form=True,
    ))
