from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import content
from .common import ctx, roles
from .models import Appointment, Artifact, Edition, Event, Proposal, Release, Version


def root(request):
    return redirect("reader", project_id="tjsm")


def citations(project, items):
    ids = {c["version"] for c in items}
    states = {v.pk: not (v.hidden or v.artifact.hidden) for v in
              Version.objects.filter(artifact__project=project, pk__in=ids).select_related("artifact")}
    return [{**c, "url": content.version_url(project, c),
             "restricted": not states.get(c["version"], False)} for c in items]


def edition_view(request, project, release=None, edition=None):
    document = release.manifest["passages"] if release else edition.document if edition else []
    numbering = release.manifest["numbering"] if release else None
    rows = content.presentation(document, numbering=numbering)
    for row in rows:
        row["citations"] = citations(project, row.get("citations", []))
    releases = list(Release.objects.filter(project=project).order_by("-created"))
    tags_by_anchor = {}
    for item in releases:
        for anchor in item.manifest["numbering"]:
            tags_by_anchor.setdefault(anchor, []).append(item.tag)
    for row in rows:
        row["release_tags"] = tags_by_anchor.get(row["id"], [])
    return render(request, "pilot/reader.html", ctx(
        project, request, edition=edition, release=release, rows=rows,
        releases=releases,
        historical=edition and edition.pk != project.current_id,
    ))


def reader(request, project):
    return edition_view(request, project, edition=project.current)


def history_reader(request, project, edition_id):
    return edition_view(request, project, edition=get_object_or_404(Edition, project=project, pk=edition_id))


def released(request, project, tag):
    release = get_object_or_404(Release, project=project, tag=tag)
    return edition_view(request, project, release=release, edition=release.edition)


def panel(request, project, anchor, tab, edition_id=None, tag=None):
    edition = get_object_or_404(Edition, project=project, pk=edition_id) if edition_id else project.current
    release = get_object_or_404(Release, project=project, tag=tag) if tag else None
    if release:
        edition = release.edition
    document = release.manifest["passages"] if release else edition.document if edition else []
    row = content.get_passage(document, anchor)
    if not row or tab not in {"sources", "workshop", "history", "suggest"}:
        raise Http404
    prior = None
    history = []
    for version in Edition.objects.filter(project=project).order_by("pk"):
        item = content.get_passage(version.document, anchor)
        position = next((i for i, entry in enumerate(version.document) if entry["id"] == anchor), None)
        state = (position, item)
        if item and state != prior:
            history.append(version)
        prior = state
    visible_versions = Version.objects.filter(
        artifact__project=project, artifact__collection="workshop",
        artifact__hidden=False, hidden=False
    ).select_related("artifact")
    workshop = [v for v in visible_versions if anchor in v.passages]
    base_url = (reverse("released", args=[project.pk, tag]) if release else
                reverse("historical", args=[project.pk, edition_id]) if edition_id else
                reverse("reader", args=[project.pk]))
    if release:
        context_prefix = reverse("release-panel", args=[project.pk, tag, anchor, tab])
    elif edition_id:
        context_prefix = reverse("history-panel", args=[project.pk, edition_id, anchor, tab])
    else:
        context_prefix = reverse("panel", args=[project.pk, anchor, tab])
    context_prefix = context_prefix.rstrip("/").rsplit("/", 1)[0]
    return render(request, "pilot/panel.html", ctx(
        project, request, row=row, anchor=anchor, tab=tab, page_title=tab.title(),
        citations=citations(project, row.get("citations", [])), workshop=workshop,
        history=list(reversed(history)),
        proposals=Proposal.objects.filter(project=project, passage=anchor).select_related("author"),
        back=f"{base_url}#{anchor}", live_panel=not (release or edition_id),
        context_prefix=context_prefix,
    ))


def directory(request, project):
    return render(request, "pilot/directory.html", ctx(
        project, request, page_title="Project directory",
        appointments=Appointment.objects.filter(project=project, ended__isnull=True)
        .select_related("account").order_by("role", "account__username"),
        projects=type(project).objects.order_by("short_title"),
    ))


def manifest(request, project, tag):
    release = get_object_or_404(Release, project=project, tag=tag)
    response = JsonResponse(release.manifest, json_dumps_params={"indent": 2})
    response["Content-Disposition"] = f'attachment; filename="{project.pk}-{release.tag}.json"'
    return response


def export(request, project):
    # Export public relationships and exact version identifiers, without private reports.
    artifacts = Artifact.objects.filter(project=project).prefetch_related("versions")
    data = {
        "schema": "common-measure/project-1",
        "project": project.pk, "title": project.title, "current_edition": project.current_id,
        "artifacts": [], "editions": [], "releases": [],
    }
    for artifact in artifacts:
        item = {"id": str(artifact.pk), "collection": artifact.collection, "kind": artifact.kind,
                "restricted": artifact.hidden, "parent_version": artifact.parent_id, "versions": []}
        for version in artifact.versions.order_by("number"):
            restricted = artifact.hidden or version.hidden
            details = {} if restricted else {
                "title": version.title, "creators": version.creators,
                "passages": version.passages, "rights": version.rights, "reuse": version.reuse,
            }
            item["versions"].append({
                "id": version.id, "number": version.number, "restricted": restricted,
                "related_version": version.related_id, "relation": version.relation, **details,
            })
        data["artifacts"].append(item)
    for edition in Edition.objects.filter(project=project).order_by("pk"):
        data["editions"].append({
            "id": edition.pk, "parent": edition.parent_id, "restored_from": edition.restored_from_id,
            "submitted": edition.submitted_id, "editor": edition.editor_name,
            "passages": edition.document,
        })
    data["releases"] = list(Release.objects.filter(project=project).values_list("tag", flat=True))
    response = JsonResponse(data, json_dumps_params={"indent": 2})
    response["Content-Disposition"] = f'attachment; filename="{project.pk}.json"'
    return response
