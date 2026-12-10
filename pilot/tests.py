import hashlib
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import Appointment, Artifact, Attachment, Comment, Edition, Event, Project, Proposal, Release


@override_settings(DEBUG=True, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PilotTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.files = Path(directory.name) / "files"
        options = override_settings(PRIVATE_FILES=self.files)
        options.enable()
        self.addCleanup(options.disable)
        self.project = Project.objects.get(pk="tjsm")

    def login(self, name):
        client = Client()
        client.force_login(self.user(name))
        return client

    def user(self, name):
        return get_user_model().objects.get(username="demo-" + name)

    def url(self, route, *args, project="tjsm"):
        return reverse(route, args=[project, *args])

    def grant(self, user, role):
        return Appointment.objects.create(
            project=self.project, account=self.user(user), role=role, granted_by=self.user("director")
        )

    def deposit_data(self, *, reuse=True, **changes):
        return {
            "kind": "note", "title": "Symmetry explanation", "creators": "Ira Reed",
            "description": "Clear fractions, then reflect q.", "rights": "Local fixture.",
            "reuse": "on" if reuse else "", "passages": ["chord-cauchy"],
            "files": SimpleUploadedFile("notes.txt", b"Draft notes."),
            **changes,
        }

    def deposit(self, client=None, url=None, **data):
        client = client or self.login("author")
        response = client.post(url or self.url("deposit"), self.deposit_data(**data))
        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        return Artifact.objects.get(project=self.project, versions__title="Symmetry explanation",
                                    versions__number=1)

    def proposal(self, author=None, version=None, text="Explain the reflection in the weighted denominator."):
        data = {"base": self.project.current_id, "expected": 0, "replacement": text,
                "explanation": "A local proposed edit.", "operation": "submit"}
        if version:
            data.update(evidence_0=version.pk, use_0="adaptation")
        response = (author or self.login("author")).post(self.url("propose", "chord-cauchy"), data)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        return Proposal.objects.filter(project=self.project).latest("pk")

    def preview(self, editor, proposal, **extra):
        response = editor.post(self.url("decide", proposal.pk), {
            "base": Project.objects.get(pk="tjsm").current_id, "expected": proposal.current_id,
            "reason": "Adopt the explanation.", "action": "integrate", "operation": "preview", **extra,
        })
        self.assertContains(response, "Integrate previewed revision")
        return response.context["preview_token"]

    def integrate(self, editor, proposal, token):
        return editor.post(self.url("decide", proposal.pk), {"operation": "apply", "preview_token": token})

    def release(self, editor, tag="0.1"):
        current = Project.objects.get(pk="tjsm").current_id
        response = editor.post(self.url("release"), {"base": current, "tag": tag, "confirm": "on"})
        self.assertEqual(response.status_code, 302)
        return Release.objects.get(project=self.project, tag=tag)

    def edit(self, editor, *, position=1, **extra):
        current = Project.objects.get(pk="tjsm").current
        return editor.post(self.url("edit", "chord-cauchy"), {
            "base": current.pk, "section": "The chord calculation", "title": "Two measures on one chord",
            "kind": "lemma", "position": position, "replacement": r"New live paragraph. See [[uniform-cauchy]].",
            "summary": "Local editorial revision.", "operation": "submit", "keep_citations": "1", **extra,
        })

    def appointment(self, client, username, role, change):
        return client.post(self.url("board"), {
            "username": username, "role": role, "change": change, "reason": "Fixture role change.", "confirm": "on"
        })

    def test_anonymous_reader_sources_and_anchor(self):
        self.assertRedirects(self.client.get("/"), self.url("reader"))
        reader = self.client.get(self.url("reader"))
        self.assertContains(reader, 'id="chord-cauchy"')
        self.assertContains(reader, 'href="#uniform-cauchy"')
        self.assertContains(reader, "Lemma 1")
        response = self.client.get(self.url("panel", "chord-cauchy", "sources"))
        self.assertContains(response, "Where symmetry enters")
        self.assertContains(response, self.url("reader") + "#chord-cauchy")

    def test_roles_and_cross_project_objects_denied_without_writes(self):
        proposal = self.proposal()
        self.grant("moderator", "moderator")
        count = Event.objects.count()
        for actor, url, payload in [
            ("author", self.url("edit", "chord-cauchy"), {}),
            ("author", self.url("decide", proposal.pk), {}),
            ("moderator", self.url("release"), {}),
            ("director", self.url("edit", "chord-cauchy"), {}),
            ("editor", self.url("board"), {"username": "demo-author", "role": "editor"}),
            ("other-editor", self.url("edit", "chord-cauchy"), {}),
        ]:
            self.assertEqual(self.login(actor).post(url, payload).status_code, 403)
        self.assertEqual(Event.objects.count(), count)
        item = self.deposit()
        other = self.login("other-editor")
        for url in [self.url("decide", proposal.pk, project="isolation"),
                    self.url("version", item.pk, 1, project="isolation"),
                    self.url("download", item.versions.get().files.get().pk, project="isolation")]:
            self.assertEqual(other.get(url).status_code, 404)

    def test_director_change_log_last_director_and_immediate_revocation(self):
        director = self.login("director")
        moderator = self.login("moderator")
        self.assertContains(self.appointment(director, "demo-director", "director", "revoke"),
                            "Keep at least one active director.")
        self.assertEqual(moderator.get(self.url("moderation")).status_code, 403)
        self.assertEqual(self.appointment(director, "demo-moderator", "moderator", "grant").status_code, 302)
        self.assertEqual(moderator.get(self.url("moderation")).status_code, 200)
        self.assertEqual(self.appointment(director, "demo-moderator", "moderator", "revoke").status_code, 302)
        self.assertEqual(moderator.get(self.url("moderation")).status_code, 403)
        event = Event.objects.get(project=self.project, action="appointment-revoke")
        self.assertEqual(event.account, self.user("moderator"))
        self.assertEqual(event.actor, self.user("director"))

    def test_revoked_collaborator_cannot_submit_a_previously_loaded_form(self):
        author = self.login("author")
        item = self.deposit(author)
        editor = self.login("editor")
        append = self.url("append", item.pk)
        manage = self.url("collaboration", item.pk)
        self.assertEqual(editor.get(append).status_code, 403)
        author.post(manage, {"username": "demo-editor", "change": "grant"})
        self.assertContains(editor.get(append), "Append version")
        author.post(manage, {"username": "demo-editor", "change": "revoke"})
        self.assertEqual(editor.post(append, self.deposit_data()).status_code, 403)
        self.assertEqual(item.versions.count(), 1)
        self.assertEqual(len(list(self.files.iterdir())), 1)

    def test_reviews_remain_on_the_old_proposal_revision(self):
        proposal = self.proposal()
        author = self.login("author")
        self.assertEqual(author.post(self.url("review", proposal.pk, 1), {}).status_code, 403)
        self.grant("author", "reviewer")
        self.assertEqual(author.post(self.url("review", proposal.pk, 1), {}).status_code, 403)
        reviewer = self.login("reviewer")
        response = reviewer.post(self.url("review", proposal.pk, 1),
                                 {"assessment": "supports", "rationale": "Favorable fictional review."})
        self.assertEqual(response.status_code, 302)
        revised = author.post(self.url("revise", proposal.pk), {
            "base": self.project.current_id, "expected": proposal.current_id, "replacement": "Rewritten paragraph.",
            "explanation": "Changed the text.", "operation": "submit",
        })
        self.assertEqual(revised.status_code, 302)
        self.assertNotContains(author.get(revised.url), "Favorable fictional review.")
        old = author.get(self.url("proposal-revision", proposal.pk, 1))
        self.assertContains(old, "Favorable fictional review.")
        self.assertContains(old, "(historical)")

    def test_competing_previews_cannot_overwrite_or_integrate_twice(self):
        self.grant("other-editor", "editor")
        first_editor = self.login("editor")
        second_editor = self.login("other-editor")
        first = self.proposal(text="First candidate.")
        second = self.proposal(text="Second candidate.")
        first_token = self.preview(first_editor, first)
        second_token = self.preview(second_editor, second)
        self.assertEqual(self.integrate(first_editor, first, first_token).status_code, 302)
        stale = self.integrate(second_editor, second, second_token)
        self.assertContains(stale, "Open fresh preview", status_code=409)
        self.assertContains(second_editor.get(self.url("decide", second.pk)), "Changes since submission")
        self.assertEqual(self.integrate(first_editor, first, first_token).status_code, 409)
        self.assertEqual(Edition.objects.filter(project=self.project, submitted__isnull=False).count(), 1)
        second.refresh_from_db()
        self.assertEqual(second.status, "open")
        self.assertEqual(self.integrate(second_editor, second, self.preview(second_editor, second)).status_code, 302)

    def test_reuse_permission_and_editor_rewrite_require_preview(self):
        editor = self.login("editor")
        item = self.deposit(reuse=False)
        proposal = self.proposal(version=item.versions.get())
        data = {"base": self.project.current_id, "expected": proposal.current_id, "reason": "Adopt draft",
                "action": "integrate", "operation": "preview"}
        response = editor.post(self.url("decide", proposal.pk), data)
        self.assertContains(response, "requires reuse permission")
        self.assertNotContains(response, "Integrate previewed revision")
        self.assertEqual(self.integrate(editor, proposal, "tampered").status_code, 409)
        rewrite = self.proposal(text="Submitted original.")
        token = self.preview(editor, rewrite, replacement="A substantive editor rewrite.")
        self.assertEqual(self.integrate(editor, rewrite, token).status_code, 302)
        self.assertContains(self.client.get(self.url("reader")), "Editorial rewrite: Ari Lark")
        self.assertEqual(rewrite.current.replacement, "Submitted original.")

    def test_restricted_cited_version_preserves_frozen_citation_and_blocks_files(self):
        item = self.deposit()
        version = item.versions.get()
        editor = self.login("editor")
        proposal = self.proposal(version=version)
        self.integrate(editor, proposal, self.preview(editor, proposal))
        self.release(editor)
        download = self.url("download", version.files.get().pk)
        self.assertEqual(b"".join(self.client.get(download).streaming_content), b"Draft notes.")
        self.grant("moderator", "moderator")
        moderator = self.login("moderator")
        self.assertEqual(moderator.post(self.url("moderate", "version", version.pk, "hide"),
                                        {"reason": "Private moderation reason."}).status_code, 302)
        release = self.client.get(self.url("released", "0.1"))
        self.assertContains(release, "restricted")
        self.assertContains(release, self.url("version", item.pk, 1))
        self.assertNotContains(release, "Private moderation reason.")
        restricted = self.client.get(self.url("version", item.pk, 1))
        self.assertContains(restricted, "This version is restricted")
        self.assertNotContains(restricted, "notes.txt")
        self.assertEqual(self.client.get(download).status_code, 403)
        self.assertEqual(moderator.get(download).status_code, 403)
        self.assertEqual(self.client.get(self.url("file-preview", version.files.get().pk)).status_code, 403)
        self.assertEqual(moderator.post(self.url("moderate", "version", version.pk, "restore"),
                                        {"reason": "Restore material."}).status_code, 302)
        self.assertEqual(self.client.get(download).status_code, 200)

    def test_versions_display_names_move_and_restore_do_not_change_release(self):
        author = self.login("author")
        item = self.deposit(author)
        v1 = item.versions.get()
        editor = self.login("editor")
        proposal = self.proposal(version=v1)
        self.integrate(editor, proposal, self.preview(editor, proposal))
        released = self.release(editor)
        frozen = self.client.get(self.url("manifest", "0.1")).content
        self.deposit(author, self.url("append", item.pk), creators="Ira Reed, revised display")
        author.post(reverse("profile"), {"display_name": "New display name"})
        self.assertEqual(self.edit(editor, position=3).status_code, 302)
        live = self.client.get(self.url("reader"))
        self.assertContains(live, 'id="chord-cauchy"')
        self.assertContains(live, "New live paragraph.")
        self.assertNotContains(self.client.get(self.url("released", "0.1")), "New live paragraph.")
        current = Project.objects.get(pk="tjsm").current
        self.assertEqual(editor.post(self.url("restore", released.edition_id), {
            "base": current.pk, "reason": "Restore prior text and order."
        }).status_code, 302)
        restored = Project.objects.get(pk="tjsm").current
        self.assertEqual(restored.parent, current)
        self.assertEqual(restored.restored_from, released.edition)
        self.assertContains(self.client.get(self.url("historical", current.pk)), "New live paragraph.")
        self.assertContains(self.client.get(self.url("reader")), "Ira Reed · v1")
        self.assertEqual(self.client.get(self.url("manifest", "0.1")).content, frozen)

    def test_safe_paths_limits_and_content(self):
        author = self.login("author")
        for path in ["../notes.txt", "folder/../../notes.txt", "/notes.txt", "C:\\notes.txt", "folder//notes.txt"]:
            response = author.post(self.url("deposit"), self.deposit_data(paths=path))
            self.assertContains(response, "Use safe relative file paths")
        raw = (b'--cm-test\r\nContent-Disposition: form-data; name="files"; '
               b'filename="../notes.txt"\r\nContent-Type: text/plain\r\n\r\nhello\r\n--cm-test--\r\n')
        self.assertEqual(author.post(self.url("deposit"), raw,
                                      content_type="multipart/form-data; boundary=cm-test").status_code, 400)
        with override_settings(CM_MAX_FILE_BYTES=3):
            response = author.post(self.url("deposit"), self.deposit_data())
            self.assertContains(response, "per-file limit")
        with override_settings(CM_MAX_REQUEST_BYTES=10):
            self.assertEqual(author.post(self.url("deposit"), self.deposit_data()).status_code, 413)
        with override_settings(DATA_UPLOAD_MAX_NUMBER_FILES=1):
            response = author.post(self.url("deposit"), self.deposit_data(files=[
                SimpleUploadedFile("one.txt", b"1"), SimpleUploadedFile("two.txt", b"2")
            ]))
            self.assertEqual(response.status_code, 400)
        bad = author.post(self.url("deposit"), self.deposit_data(external_url="javascript:alert(1)"))
        self.assertContains(bad, "Enter a valid URL")
        self.assertFalse(self.files.exists())
        item = self.deposit(author, files=[
            SimpleUploadedFile("notes.txt", b"<script>alert(1)</script>"),
            SimpleUploadedFile("Chord.lean", b"def chord := 1")
        ], paths="notes/notes.txt\nlean/Chord.lean")
        attachment = item.versions.get().files.get(path="notes/notes.txt")
        self.assertEqual(attachment.digest, hashlib.sha256(b"<script>alert(1)</script>").hexdigest())
        download = self.client.get(self.url("download", attachment.pk))
        self.assertEqual(download["Content-Type"], "application/octet-stream")
        self.assertIn("attachment", download["Content-Disposition"])
        self.assertEqual(download["X-Content-Type-Options"], "nosniff")
        preview = self.client.get(self.url("file-preview", attachment.pk))
        self.assertContains(preview, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(preview, "<script>alert(1)</script>")
        editor = self.login("editor")
        response = self.edit(editor, replacement=r"<script>alert(1)</script> \(\href{javascript:alert(1)}{bad}\)")
        self.assertEqual(response.status_code, 302)
        reader = self.client.get(self.url("reader"))
        self.assertContains(reader, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(reader, "<script>alert(1)</script>")

    def test_storage_failure_rolls_back_new_records_and_files(self):
        author = self.login("author")
        with patch.object(Attachment, "save", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                author.post(self.url("deposit"), self.deposit_data())
        self.assertFalse(Artifact.objects.filter(versions__title="Symmetry explanation").exists())
        self.assertEqual(list(self.files.iterdir()), [])

    def test_invalid_references_and_duplicate_releases_are_rejected(self):
        editor = self.login("editor")
        self.assertContains(self.edit(editor, replacement="Broken [[missing-anchor]]."), "missing anchors")
        self.assertEqual(Edition.objects.filter(project=self.project).count(), 1)
        self.release(editor)
        result = editor.post(self.url("release"), {"base": self.project.current_id, "tag": "0.1", "confirm": "on"})
        self.assertContains(result, "already in use")
        self.assertEqual(Release.objects.count(), 1)

    def test_signup_and_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)
        data = {"username": "fictional-new", "first_name": "Fictional Writer",
                "password1": "Secure-fictional-837", "password2": "Secure-fictional-837"}
        self.assertEqual(client.post(reverse("signup"), data).status_code, 403)
        client.get(reverse("signup"))
        data["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
        self.assertEqual(client.post(reverse("signup"), data).status_code, 302)
        self.assertContains(client.get(self.url("workshop")), "Deposit contribution")

    def test_fork_and_discussion_moderation_leave_deposit_and_edition_intact(self):
        item = self.deposit()
        version = item.versions.get()
        fork = self.login("lean").post(self.url("fork", item.pk, 1), self.deposit_data(title="Independent fork"))
        self.assertEqual(fork.status_code, 302)
        new = Artifact.objects.get(parent=version)
        self.assertEqual(new.owner, self.user("lean"))
        self.assertContains(self.client.get(fork.url), "Ira Reed")
        author, moderator = self.login("author"), self.login("moderator")
        self.grant("moderator", "moderator")
        url = self.url("comment", "artifact", item.pk)
        author.post(url, {"body": "Fictional disputed comment."})
        comment = Comment.objects.get(artifact=item)
        self.assertEqual(moderator.post(self.url("moderate", "artifact-comment", comment.pk, "hide"),
                                        {"reason": "Private reason."}).status_code, 302)
        view = self.client.get(self.url("version", item.pk, 1))
        self.assertContains(view, "Comment hidden by moderation.")
        self.assertNotContains(view, "Fictional disputed comment.")
        moderator.post(self.url("moderate", "artifact", item.pk, "lock"), {"reason": "Pause discussion."})
        self.assertEqual(author.post(url, {"body": "Disallowed post"}).status_code, 403)
        self.assertEqual(Project.objects.get(pk="tjsm").current_id, self.project.current_id)



    def test_source_can_be_registered_without_upload_and_followed_by_a_new_version(self):
        editor = self.login("editor")
        data = self.deposit_data(files=[], origin="Fictional archive", citation="Fictional citation",
                                 external_url="https://example.test/a")
        response = editor.post(self.url("new-source"), data)
        self.assertEqual(response.status_code, 302)
        source = Artifact.objects.get(versions__title="Symmetry explanation")
        self.assertFalse(source.versions.get().files.exists())
        response = editor.post(self.url("append", source.pk), self.deposit_data(
            title="Corrected citation", origin="Fictional archive", citation="Second edition",
            archive_authorized="on",
        ))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(source.versions.get(number=2).related, source.versions.get(number=1))
        self.assertEqual(source.versions.get(number=1).citation, "Fictional citation")


    def test_passage_restore_preserves_unrelated_changes_and_full_restore_leaves_notice(self):
        editor = self.login("editor")
        original = self.project.current
        self.assertEqual(self.edit(editor).status_code, 302)
        live = Project.objects.get(pk="tjsm").current
        self.assertEqual(editor.post(self.url("new-passage"), {
            "base": live.pk, "section": "The harmonic representation", "title": "New statement",
            "anchor": "new-statement", "kind": "theorem", "position": len(live.document) + 1,
            "replacement": "A later statement.", "summary": "Add a statement.", "operation": "submit",
        }).status_code, 302)
        live = Project.objects.get(pk="tjsm").current
        release = self.release(editor)
        response = editor.post(self.url("restore", original.pk) + "?passage=chord-cauchy", {
            "base": live.pk, "reason": "Restore the original lemma only."
        })
        self.assertEqual(response.url, self.url("reader") + "#chord-cauchy")
        reader = self.client.get(self.url("reader"))
        self.assertContains(reader, "A later statement.")
        self.assertNotContains(reader, "New live paragraph.")
        live = Project.objects.get(pk="tjsm").current
        self.assertEqual(editor.post(self.url("restore", original.pk), {
            "base": live.pk, "reason": "Restore the whole initial edition."
        }).status_code, 302)
        self.assertContains(self.client.get(self.url("reader")), 'id="new-statement"')
        self.assertContains(self.client.get(self.url("reader")), "This passage is retired in this edition.")
        self.assertContains(self.client.get(self.url("released", release.tag)), "A later statement.")
