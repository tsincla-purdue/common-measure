from django import forms
from django.contrib.auth import get_user_model, login
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .common import account, apply_error, artifact_for, ctx, event, name, require
from .forms import CommentForm, PolicyForm, ReasonForm, RoleForm
from .models import Appointment, Comment, Event, Flag, Project, Proposal, ProposalRevision, Version


class Registration(UserCreationForm):
    first_name = forms.CharField(label="Display name", max_length=150, required=False)

    class Meta(UserCreationForm.Meta):
        fields = ("username", "first_name")

    def clean_username(self):
        username = super().clean_username()
        if get_user_model().objects.filter(username__iexact=username).exists():
            raise ValidationError("An account with that username already exists.")
        return username


def signup(request):
    form = Registration(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if get_user_model().objects.filter(username__iexact=form.cleaned_data["username"]).exists():
                form.add_error("username", "An account with that username already exists.")
            else:
                user = form.save()
                login(request, user)
                return redirect("home")
    return render(request, "pilot/form.html", {"form": form, "page_title": "Create account", "submit": "Create account"})


def profile(request):
    if not request.user.is_authenticated:
        return redirect("login")
    form = forms.Form(request.POST or None, initial={"display_name": request.user.first_name})
    form.fields["display_name"] = forms.CharField(max_length=150, required=False)
    if request.method == "POST" and form.is_valid():
        request.user.first_name = form.cleaned_data["display_name"]
        request.user.save(update_fields=["first_name"])
        return redirect("home")
    return render(request, "pilot/form.html", {"form": form, "page_title": "Account", "submit": "Save display name"})


@never_cache
def board(request, project):
    require(project, request.user, "director")
    lookup = request.GET.get("username", "").strip()[:150]
    found = get_user_model().objects.filter(username__iexact=lookup).first() if lookup else None
    form = RoleForm(request.POST or None, initial={"username": found.username} if found else {})
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                require(project, request.user, "director")
                affected = account(data["username"])
                active = Appointment.objects.filter(project=project, account=affected,
                                                    role=data["role"], ended__isnull=True)
                if data["change"] == "grant":
                    if active.exists():
                        raise ValidationError("This appointment is already active.")
                    Appointment.objects.create(project=project, account=affected, role=data["role"],
                                               granted_by=request.user)
                else:
                    if not active.exists():
                        raise ValidationError("This appointment is already inactive.")
                    if data["role"] == "director" and Appointment.objects.filter(
                        project=project, role="director", ended__isnull=True
                    ).count() <= 1:
                        raise ValidationError("Keep at least one active director.")
                    active.update(ended=timezone.now())
                event(project, request.user, f"appointment-{data['change']}", data["role"],
                      data["reason"], account=affected)
            return redirect("board", project.pk)
        except ValidationError as error:
            apply_error(form, error)
    return render(request, "pilot/board.html", ctx(
        project, request, form=form, lookup=lookup, found=found, page_title="Project administration",
        appointments=Appointment.objects.filter(project=project, ended__isnull=True).select_related("account"),
        logs=Event.objects.filter(Q(action__startswith="appointment-") | Q(action="policy"), project=project)
            .select_related("actor", "account").order_by("-pk"),
    ))


def policy(request, project):
    require(project, request.user, "director")
    form = PolicyForm(request.POST or None, initial={"policy": project.policy})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            require(project, request.user, "director")
            Project.objects.filter(pk=project.pk).update(policy=form.cleaned_data["policy"])
            event(project, request.user, "policy", project.pk, form.cleaned_data["reason"])
        return redirect("directory", project.pk)
    return render(request, "pilot/form.html", ctx(
        project, request, form=form, page_title="Amend editorial policy", submit="Save policy"
    ))


def target_for(project, kind, key):
    if kind == "artifact":
        return artifact_for(project, key)
    if kind == "version":
        return get_object_or_404(Version, pk=key, artifact__project=project)
    if kind == "proposal":
        return get_object_or_404(Proposal, pk=key, project=project)
    if kind == "revision":
        return get_object_or_404(ProposalRevision, pk=key, proposal__project=project)
    if kind == "artifact-comment":
        return get_object_or_404(Comment, pk=key, artifact__project=project)
    if kind == "proposal-comment":
        return get_object_or_404(Comment, pk=key, revision__proposal__project=project)
    raise Http404


def target_url(project, kind, entry):
    if kind == "artifact":
        return reverse("artifact", args=[project.pk, entry.pk])
    if kind == "version":
        return reverse("version", args=[project.pk, entry.artifact_id, entry.number])
    if kind == "proposal":
        return reverse("proposal", args=[project.pk, entry.pk])
    if kind == "artifact-comment":
        return reverse("artifact", args=[project.pk, entry.artifact_id]) + f"#comment-{entry.pk}"
    revision = entry.revision if kind == "proposal-comment" else entry
    return reverse("proposal-revision", args=[project.pk, revision.proposal_id, revision.number])


def safe_target(project, kind, key):
    try:
        return target_for(project, kind, key)
    except (ValueError, ValidationError) as error:
        raise Http404 from error


@require_POST
@transaction.atomic
def comment(request, project, kind, key):
    require(project, request.user)
    if kind not in {"artifact", "revision"}:
        raise Http404
    target = safe_target(project, kind, key)
    locked = (target.locked or target.hidden) if kind == "artifact" else target.proposal.locked
    if locked:
        raise PermissionDenied
    form = CommentForm(request.POST)
    if form.is_valid():
        Comment.objects.create(author=request.user, name=name(request.user),
                               body=form.cleaned_data["body"], **{kind: target})
        return redirect(target_url(project, kind, target))
    return render(request, "pilot/form.html", ctx(project, request, form=form,
                  page_title="Post comment", submit="Post comment"), status=400)


def flag(request, project, kind, key):
    require(project, request.user)
    target = safe_target(project, kind, key)
    form = ReasonForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        Flag.objects.create(project=project, reporter=request.user, target_type=kind,
                            target_id=str(target.pk), reason=form.cleaned_data["reason"])
        return redirect(target_url(project, kind, target))
    return render(request, "pilot/form.html", ctx(project, request, form=form,
                  page_title="Report material", submit="Send private report"))


def moderate(request, project, kind, key, action):
    require(project, request.user, "moderator")
    target = safe_target(project, kind, key)
    if action in {"hide", "restore"} and kind in {"artifact", "version", "artifact-comment", "proposal-comment"}:
        field, value = "hidden", action == "hide"
    elif action in {"lock", "reopen"} and kind in {"artifact", "proposal"}:
        field, value = "locked", action == "lock"
    else:
        raise Http404
    form = ReasonForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            require(project, request.user, "moderator")
            target = safe_target(project, kind, key)
            setattr(target, field, value)
            target.save(update_fields=[field])
            event(project, request.user, f"moderation-{action}", f"{kind}/{key}",
                  form.cleaned_data["reason"], private=True)
        return redirect(target_url(project, kind, target))
    return render(request, "pilot/form.html", ctx(project, request, form=form,
                  page_title=f"{action.title()} {kind.replace('-', ' ')}", submit=action.title()))


@never_cache
def queue(request, project):
    require(project, request.user, "moderator")
    flags = Flag.objects.filter(project=project).select_related("reporter").order_by("resolved", "-pk")
    entries = [(entry, target_url(project, entry.target_type,
                safe_target(project, entry.target_type, entry.target_id))) for entry in flags]
    return render(request, "pilot/moderation.html", ctx(
        project, request, page_title="Moderation", flags=entries,
        logs=Event.objects.filter(project=project, private=True).select_related("actor").order_by("-pk"),
    ))


def resolve(request, project, flag_id):
    require(project, request.user, "moderator")
    flag = get_object_or_404(Flag, project=project, pk=flag_id)
    form = ReasonForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            require(project, request.user, "moderator")
            if Flag.objects.filter(pk=flag.pk, resolved__isnull=True).update(resolved=timezone.now()):
                event(project, request.user, "flag-resolved", flag.pk, form.cleaned_data["reason"], private=True)
        return redirect("moderation", project.pk)
    return render(request, "pilot/form.html", ctx(project, request, form=form,
                  page_title="Resolve report", submit="Resolve report"))
