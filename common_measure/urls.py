from functools import wraps

from django.contrib.auth import views as auth_views
from django.shortcuts import get_object_or_404
from django.urls import path
from django.views.decorators.http import require_safe

from pilot import artifacts, editorial, governance, reader
from pilot.models import Project


def project_view(view, **options):
    @wraps(view)
    def wrapped(request, project_id, **kwargs):
        project = get_object_or_404(Project.objects.select_related("current"), pk=project_id)
        return view(request, project, **kwargs, **options)
    return wrapped


def route(pattern, view, name, *, safe=True, **options):
    view = require_safe(view) if safe else view
    return path("p/<slug:project_id>/" + pattern, project_view(view, **options), name=name)


urlpatterns = [
    path("", require_safe(reader.root), name="home"),
    path("account/login/", auth_views.LoginView.as_view(template_name="pilot/login.html"), name="login"),
    path("account/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("account/signup/", governance.signup, name="signup"),
    path("account/profile/", governance.profile, name="profile"),
    route("", reader.reader, "reader"),
    route("at/<slug:anchor>/<slug:tab>/", reader.panel, "panel"),
    route("edition/<int:edition_id>/", reader.history_reader, "historical"),
    route("edition/<int:edition_id>/at/<slug:anchor>/<slug:tab>/", reader.panel, "history-panel"),
    route("edition/<int:edition_id>/restore/", editorial.restore, "restore", safe=False),
    route("release/<str:tag>/", reader.released, "released"),
    route("release/<str:tag>/at/<slug:anchor>/<slug:tab>/", reader.panel, "release-panel"),
    route("release/<str:tag>/manifest.json", reader.manifest, "manifest"),
    route("release-preview/", editorial.release, "release", safe=False),
    route("project/", reader.directory, "directory"),
    route("export.json", reader.export, "export"),
    route("board/", governance.board, "board", safe=False),
    route("board/policy/", governance.policy, "policy", safe=False),
    route("moderation/", governance.queue, "moderation"),
    route("moderation/report/<int:flag_id>/", governance.resolve, "resolve", safe=False),
    route("flag/<slug:kind>/<str:key>/", governance.flag, "flag", safe=False),
    route("moderate/<slug:kind>/<str:key>/<slug:action>/", governance.moderate, "moderate", safe=False),
    route("comment/<slug:kind>/<str:key>/", governance.comment, "comment", safe=False),
    route("workshop/", artifacts.listing, "workshop", collection="workshop"),
    route("sources/", artifacts.listing, "sources", collection="source"),
    route("workshop/new/", artifacts.deposit, "deposit", safe=False, collection="workshop"),
    route("sources/new/", artifacts.deposit, "new-source", safe=False, collection="source"),
    route("artifact/<uuid:artifact_id>/", artifacts.latest, "artifact"),
    route("artifact/<uuid:artifact_id>/new/", artifacts.deposit, "append", safe=False),
    route("artifact/<uuid:artifact_id>/collaboration/", artifacts.collaboration, "collaboration", safe=False),
    route("artifact/<uuid:artifact_id>/v/<int:number>/", artifacts.view, "version"),
    route("artifact/<uuid:artifact_id>/v/<int:parent_number>/fork/", artifacts.deposit, "fork", safe=False),
    route("artifact/<uuid:artifact_id>/v/<int:parent_number>/related-note/", artifacts.deposit,
          "related-note", safe=False, related_note=True),
    route("attachment/<int:attachment_id>/", artifacts.download, "download"),
    route("attachment/<int:attachment_id>/preview/", artifacts.preview_file, "file-preview"),
    route("proposals/", editorial.proposal_list, "proposals"),
    route("propose/<slug:anchor>/", editorial.submit, "propose", safe=False),
    route("proposal/<int:proposal_id>/", editorial.proposal_view, "proposal"),
    route("proposal/<int:proposal_id>/revise/", editorial.submit, "revise", safe=False),
    route("proposal/<int:proposal_id>/withdraw/", editorial.withdraw, "withdraw", safe=False),
    route("proposal/<int:proposal_id>/decide/", editorial.decide, "decide", safe=False),
    route("proposal/<int:proposal_id>/r/<int:number>/", editorial.proposal_view, "proposal-revision"),
    route("proposal/<int:proposal_id>/r/<int:number>/review/", editorial.review, "review", safe=False),
    route("edit/new/", editorial.edit, "new-passage", safe=False),
    route("edit/<slug:anchor>/", editorial.edit, "edit", safe=False),
]
