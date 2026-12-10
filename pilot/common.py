from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, render

from .models import Appointment, Artifact, Event, Version


def name(user):
    return user.get_full_name() or user.get_username()


def roles(project, user):
    return set(Appointment.objects.filter(
        project=project, account=user, ended__isnull=True
    ).values_list("role", flat=True)) if user.is_authenticated else set()


def require(project, user, *options):
    if not user.is_authenticated or (options and not roles(project, user).intersection(options)):
        raise PermissionDenied


def ctx(project, request, **extra):
    return {"project": project, "roles": roles(project, request.user), **extra}


def event(project, actor, action, target, reason, **fields):
    return Event.objects.create(
        project=project, actor=actor, action=action, target=str(target), reason=reason, **fields
    )


def artifact_for(project, key):
    return get_object_or_404(Artifact, project=project, pk=key)


def version_for(project, key, number):
    return get_object_or_404(Version.objects.select_related("artifact"),
                             artifact__project=project, artifact_id=key, number=number)


def available_versions(project):
    return Version.objects.filter(
        artifact__project=project, artifact__hidden=False, hidden=False
    ).select_related("artifact").order_by("title", "artifact_id", "number")


def account(username):
    return get_object_or_404(get_user_model(), username__iexact=username)


def apply_error(form, error):
    for message in error.messages:
        form.add_error(None, message)


def conflict(request, project, message, url=None, changes=""):
    return render(request, "pilot/conflict.html", ctx(project, request, message=message,
                  refresh_url=url, changes=changes, page_title="Refresh required"), status=409)


class Stale(Exception):
    pass


def model_choice(version):
    return f"{version.title} · v{version.number} · {version.creators}"


def reuse_ancestors(project, version):
    """Check an exact version and its pinned fork ancestry; return the upstream versions."""
    upstream = []
    seen = set()
    current = version
    while True:
        artifact = current.artifact
        if (artifact.project_id != project.pk or artifact.pk in seen
                or current.hidden or artifact.hidden):
            raise ValidationError("An upstream version is unavailable for reuse.")
        if not current.reuse:
            if upstream:
                raise ValidationError("Reuse permission is required on every upstream fork version.")
            raise ValidationError("Quotation or adaptation requires reuse permission on the pinned version.")
        seen.add(artifact.pk)
        if not artifact.parent_id:
            return upstream
        current = available_versions(project).filter(pk=artifact.parent_id).first()
        if not current:
            raise ValidationError("An upstream version is unavailable for reuse.")
        upstream.append(current)


def may_fork(project, version):
    try:
        reuse_ancestors(project, version)
    except ValidationError:
        return False
    return True
