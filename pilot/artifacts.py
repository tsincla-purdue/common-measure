from pathlib import PurePosixPath

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import files
from .common import account, apply_error, artifact_for, ctx, event, name, require, version_for
from .forms import DepositForm
from .models import Artifact, Attachment, Comment, Edition, Project, Release, Version


def listing(request, project, collection):
    versions = Version.objects.filter(
        artifact__project=project, artifact__collection=collection,
        artifact__hidden=False, hidden=False
    ).select_related("artifact", "artifact__owner").order_by("-number", "-pk")
    passage = request.GET.get("passage", "")
    contributor = request.GET.get("contributor", "").strip()
    kind = request.GET.get("kind", "")
    if contributor:
        versions = versions.filter(artifact__owner__username__icontains=contributor)
    if kind:
        versions = versions.filter(artifact__kind=kind)
    latest = {}
    for version in versions:
        if not passage or passage in version.passages:
            latest.setdefault(version.artifact_id, version)
    return render(request, "pilot/listing.html", ctx(
        project, request, entries=list(latest.values()), collection=collection,
        kinds=Artifact.Kind.choices, passage=passage, contributor=contributor, kind=kind,
        page_title="Workshop" if collection == "workshop" else "Sources",
        passages=project.current.document if project.current else [],
    ))


def may_append(artifact, user):
    return user.is_authenticated and (
        artifact.owner_id == user.pk or artifact.collaborators.filter(pk=user.pk).exists()
    )


def view(request, project, artifact_id, number):
    version = version_for(project, artifact_id, number)
    artifact = version.artifact
    restricted = artifact.hidden or version.hidden
    versions = artifact.versions.order_by("number")
    public_data = {}
    if not restricted:
        versions_in_editions = [
            (edition, row) for edition in Edition.objects.filter(project=project).order_by("-pk")
            for row in edition.document if any(c["version"] == version.pk for c in row.get("citations", []))
        ]
        releases = [
            (release, row) for release in Release.objects.filter(project=project).order_by("-pk")
            for row in release.manifest["passages"]
            if any(c["version"] == version.pk for c in row.get("citations", []))
        ]
        related = Version.objects.filter(artifact__project=project, artifact__hidden=False, hidden=False)
        public_data = {
            "uses": versions_in_editions, "release_uses": releases,
            "related_entries": related.filter(related=version),
            "forks": related.filter(artifact__parent=version, number=1),
            "comments": Comment.objects.filter(artifact=artifact).order_by("created"),
        }
    response = render(request, "pilot/artifact.html", ctx(
        project, request, artifact=artifact, version=version, versions=versions,
        restricted=restricted, can_append=not restricted and may_append(artifact, request.user),
        owner=request.user.pk == artifact.owner_id,
        page_title="Restricted deposit" if restricted else version.title, **public_data,
    ))
    response["Cache-Control"] = "private, no-store"
    return response


def latest(request, project, artifact_id):
    artifact = artifact_for(project, artifact_id)
    versions = artifact.versions.order_by("-number")
    version = (versions.filter(hidden=False).first() if not artifact.hidden else None) or versions.first()
    if not version:
        raise Http404
    return redirect("version", project.pk, artifact.pk, version.number)


def deposit(request, project, collection=None, artifact_id=None, parent_number=None):
    artifact = artifact_for(project, artifact_id) if artifact_id else None
    parent = version_for(project, artifact_id, parent_number) if parent_number else None
    if artifact:
        collection = artifact.collection
    source = collection == Artifact.Collection.SOURCE
    require(project, request.user, *(["editor"] if source and (not artifact or parent) else []))
    if artifact and (artifact.hidden or (parent and parent.hidden)):
        raise Http404
    if artifact and not parent and not may_append(artifact, request.user):
        raise PermissionDenied
    previous = artifact.versions.order_by("-number").first() if artifact else None
    initial = {}
    if previous and (not previous.hidden or parent):
        original = parent or previous
        initial = {key: getattr(original, key) for key in (
            "title", "creators", "description", "rights", "date_label", "origin", "citation", "passages",
            "external_url", "commit",
        )}
        initial["kind"] = artifact.kind
        if parent:
            initial.pop("creators", None)
    title = "Register source" if source and not artifact else (
        "Fork exact version" if parent else "Append version" if artifact else "Deposit contribution"
    )
    if not artifact and request.GET.get("passage"):
        initial["passages"] = [request.GET["passage"]]
    form = DepositForm(request.POST or None, request.FILES or None, project=project,
                       source=source, initial=initial)
    if artifact and not parent:
        form.fields.pop("kind")
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        written = []
        committed = False
        try:
            paths = files.prepare_paths(data["files"], data["paths"])
            with transaction.atomic():
                live_project = Project.objects.get(pk=project.pk)
                if artifact:
                    artifact = artifact_for(live_project, artifact.pk)
                    if artifact.hidden:
                        raise Http404
                if parent:
                    parent = version_for(live_project, artifact.pk, parent_number)
                    if parent.hidden:
                        raise Http404
                if artifact and not parent:
                    require(live_project, request.user)
                    if not may_append(artifact, request.user):
                        raise PermissionDenied
                else:
                    require(live_project, request.user, *(["editor"] if source else []))
                related = data["related"]
                if related and not Version.objects.filter(
                    pk=related.pk, artifact__project=live_project, hidden=False, artifact__hidden=False
                ).exists():
                    raise ValidationError("The selected related version is now restricted.")
                if not artifact or parent:
                    artifact = Artifact.objects.create(project=live_project, collection=collection,
                        kind=data["kind"], owner=request.user, parent=parent)
                allowed = {r["id"] for r in live_project.current.document if r["kind"] != "notice"}
                if set(data["passages"]) - allowed:
                    raise ValidationError("A selected passage is no longer active.")
                number = (artifact.versions.order_by("-number").values_list("number", flat=True).first() or 0) + 1
                fields = {key: data[key] for key in (
                    "title", "creators", "description", "rights", "reuse", "change_note", "date_label",
                    "citation", "origin", "external_url", "commit", "passages", "related", "relation",
                )}
                if source and not parent and number > 1:
                    fields.update(related=artifact.versions.get(number=number - 1), relation="supersedes")
                version = Version.objects.create(artifact=artifact, number=number, depositor=request.user,
                    formalization={key: data[key] for key in (
                        "theorem", "toolchain", "dependency", "assumptions", "gaps", "report"
                    ) if data[key]}, **fields)
                files.store(version, data["files"], paths, written)
                event(live_project, request.user, "archive-source" if source and paths else "deposit",
                      version.pk, data["change_note"])
            committed = True
            return redirect("version", project.pk, artifact.pk, version.number)
        except ValidationError as error:
            apply_error(form, error)
        finally:
            if not committed:
                for path in written:
                    path.unlink(missing_ok=True)
    return render(request, "pilot/form.html", ctx(
        project, request, form=form, page_title=title, multipart=True,
        parent=parent, submit=title,
    ))


def visible_attachment(project, attachment_id):
    attachment = get_object_or_404(Attachment.objects.select_related("version__artifact"),
                                   pk=attachment_id, version__artifact__project=project)
    if attachment.version.hidden or attachment.version.artifact.hidden:
        raise PermissionDenied("This attachment is restricted.")
    return attachment


def download(request, project, attachment_id):
    attachment = visible_attachment(project, attachment_id)
    try:
        handle = (settings.PRIVATE_FILES / str(attachment.key)).open("rb")
    except FileNotFoundError as error:
        raise Http404 from error
    response = FileResponse(handle, as_attachment=True,
        filename=PurePosixPath(attachment.path).name, content_type="application/octet-stream")
    response["Cache-Control"] = "private, no-store"
    return response


def preview_file(request, project, attachment_id):
    attachment = visible_attachment(project, attachment_id)
    if attachment.media_type != "text/plain":
        raise Http404
    limit = 64 * 1024
    try:
        with (settings.PRIVATE_FILES / str(attachment.key)).open("rb") as source:
            data = source.read(limit + 1)
    except FileNotFoundError as error:
        raise Http404 from error
    response = render(request, "pilot/file_preview.html", ctx(
        project, request, attachment=attachment,
        text=data[:limit].decode("utf-8", errors="replace"), truncated=len(data) > limit,
        page_title=attachment.path,
    ))
    response["Cache-Control"] = "private, no-store"
    return response


@require_POST
@transaction.atomic
def collaboration(request, project, artifact_id):
    require(project, request.user)
    artifact = artifact_for(project, artifact_id)
    if artifact.owner_id != request.user.pk or artifact.hidden:
        raise PermissionDenied
    if not request.POST.get("username", "").strip() or request.POST.get("change") not in {"grant", "revoke"}:
        raise Http404
    user = account(request.POST["username"].strip())
    owner_action = artifact.collaborators.add if request.POST["change"] == "grant" else artifact.collaborators.remove
    owner_action(user)
    event(project, request.user, f"collaboration-{request.POST['change']}", artifact.pk, "",
          account=user)
    return redirect("artifact", project.pk, artifact.pk)
