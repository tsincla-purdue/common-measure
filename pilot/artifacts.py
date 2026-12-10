from pathlib import PurePosixPath

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import content, files
from .common import account, apply_error, artifact_for, available_versions, ctx, event, may_fork, name, require, version_for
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


def editorial_uses(snapshot, passages, version_id):
    for passage in passages:
        matches = {origin for citation, origin in content.version_references(passage)
                   if citation["version"] == version_id}
        if matches:
            reference = next(origin for origin in ("citation", "fork", "credit") if origin in matches)
            yield snapshot, passage, reference


def view(request, project, artifact_id, number):
    version = version_for(project, artifact_id, number)
    artifact = version.artifact
    restricted = artifact.hidden or version.hidden
    versions = artifact.versions.order_by("number")
    public_data = {}
    if not restricted:
        versions_in_editions = [
            use for edition in Edition.objects.filter(project=project).order_by("-pk")
            for use in editorial_uses(edition, edition.document, version.pk)
        ]
        releases = [
            use for release in Release.objects.filter(project=project).order_by("-pk")
            for use in editorial_uses(release, release.manifest["passages"], version.pk)
        ]
        related = Version.objects.filter(artifact__project=project, artifact__hidden=False, hidden=False)
        public_data = {
            "explanation": content.render_body(version.description) if artifact.collection == "workshop" else None,
            "uses": versions_in_editions, "release_uses": releases,
            "related_entries": related.filter(related=version),
            "forks": related.filter(artifact__parent=version, number=1),
            "comments": Comment.objects.filter(artifact=artifact).order_by("created"),
        }
    fork_base = artifact.parent if not restricted else None
    can_extend_fork = not fork_base or may_fork(project, fork_base)
    response = render(request, "pilot/artifact.html", ctx(
        project, request, artifact=artifact, version=version, versions=versions,
        restricted=restricted, can_append=not restricted and can_extend_fork and may_append(artifact, request.user),
        upstream_permits_reuse=can_extend_fork,
        owner=request.user.pk == artifact.owner_id,
        can_fork=request.user.is_authenticated and not restricted and may_fork(project, version),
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


def deposit(request, project, collection=None, artifact_id=None, parent_number=None, related_note=False):
    artifact = artifact_for(project, artifact_id) if artifact_id else None
    origin = version_for(project, artifact_id, parent_number) if parent_number else None
    parent = origin if not related_note else None
    appending = bool(artifact and not origin)
    if artifact:
        collection = Artifact.Collection.WORKSHOP if related_note else artifact.collection
    source = collection == Artifact.Collection.SOURCE
    require(project, request.user, *(["editor"] if source and not appending else []))
    if (artifact and artifact.hidden) or (origin and origin.hidden):
        raise Http404
    if appending and not may_append(artifact, request.user):
        raise PermissionDenied
    fork_base = parent or (artifact.parent if appending else None)
    if fork_base and not may_fork(project, fork_base):
        raise PermissionDenied("Reuse permission from the pinned fork ancestry is required.")

    initial = {"kind": "reference" if source else "note", "creators": name(request.user)}
    if appending:
        initial["kind"] = artifact.kind
    previous = artifact.versions.order_by("-number").first() if appending else parent
    if previous and not previous.hidden:
        initial.update({key: getattr(previous, key) for key in (
            "title", "description", "rights", "date_label", "origin", "citation", "passages",
            "external_url", "commit",
        )})
        initial["kind"] = artifact.kind
        if appending:
            initial["creators"] = previous.creators
            if previous.related_id and not source and available_versions(project).filter(pk=previous.related_id).exists():
                initial.update(related=previous.related_id, relation=previous.relation)
    title = (
        "Write a related note" if related_note else "Fork exact version" if parent else
        "Append version" if appending else "Register source" if source else "Deposit contribution"
    )
    passage = None
    if not appending and project.current:
        passage = content.get_passage(project.current.document, request.GET.get("passage"))
        if passage and passage["kind"] != "notice":
            initial["passages"] = [passage["id"]]
        else:
            passage = None
    form = DepositForm(request.POST if request.method == "POST" else None, request.FILES or None,
                       project=project, source=source, appending=appending, related_note=related_note,
                       initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        written = []
        committed = False
        try:
            paths = data["upload_paths"]
            with transaction.atomic():
                live_project = Project.objects.select_related("current").get(pk=project.pk)
                if artifact:
                    artifact = artifact_for(live_project, artifact.pk)
                    if artifact.hidden:
                        raise Http404
                if origin:
                    origin = version_for(live_project, artifact.pk, parent_number)
                    if origin.hidden:
                        raise Http404
                    parent = origin if not related_note else None
                fork_base = parent or (artifact.parent if appending else None)
                if fork_base and not may_fork(live_project, fork_base):
                    raise PermissionDenied("Reuse permission from the pinned fork ancestry is required.")
                if appending:
                    require(live_project, request.user)
                    if not may_append(artifact, request.user):
                        raise PermissionDenied
                else:
                    require(live_project, request.user, *(["editor"] if source else []))
                related = origin if related_note else data.get("related")
                if related and not Version.objects.filter(
                    pk=related.pk, artifact__project=live_project, hidden=False, artifact__hidden=False
                ).exists():
                    raise ValidationError("The selected related version is now restricted.")
                allowed = {row["id"] for row in live_project.current.document if row["kind"] != "notice"}
                if set(data["passages"]) - allowed:
                    raise ValidationError("A selected passage is no longer active.")
                if not appending:
                    artifact = Artifact.objects.create(project=live_project, collection=collection,
                        kind=data["kind"], owner=request.user, parent=parent)
                number = (artifact.versions.order_by("-number").values_list("number", flat=True).first() or 0) + 1
                fields = {key: data[key] for key in (
                    "title", "creators", "description", "rights", "reuse", "change_note", "date_label",
                    "citation", "origin", "external_url", "commit", "passages",
                )}
                fields.update(related=related, relation="related" if related_note else data.get("relation", ""))
                if source and appending:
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
    selected = form["passages"].value() or []
    passage_names = [label for key, label in form.fields["passages"].choices if key in selected]
    return render(request, "pilot/deposit.html", ctx(
        project, request, form=form, page_title=title, submit=title, preselected_passage=passage,
        passage_names=passage_names,
        fork_base=fork_base, related_origin=origin if related_note else None,
        reselect_files=bool(request.FILES), sections=form.sections(),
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
