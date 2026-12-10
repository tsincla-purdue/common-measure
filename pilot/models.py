import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class Project(models.Model):
    slug = models.SlugField(primary_key=True)
    short_title = models.CharField(max_length=32)
    title = models.CharField(max_length=300)
    policy = models.TextField()
    current = models.ForeignKey(
        "Edition", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    def __str__(self):
        return self.short_title


class Appointment(models.Model):
    class Role(models.TextChoices):
        DIRECTOR = "director", "Director"
        EDITOR = "editor", "Editor"
        REVIEWER = "reviewer", "Reviewer"
        MODERATOR = "moderator", "Moderator"

    project = models.ForeignKey(Project, on_delete=models.PROTECT)
    account = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    role = models.CharField(max_length=12, choices=Role.choices)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    started = models.DateTimeField(auto_now_add=True)
    ended = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["project", "account", "role"], condition=Q(ended__isnull=True),
                name="one_active_project_appointment",
            )
        ]


class Edition(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT)
    parent = models.ForeignKey("self", null=True, on_delete=models.PROTECT)
    restored_from = models.ForeignKey(
        "self", null=True, on_delete=models.PROTECT, related_name="+"
    )
    editor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    editor_name = models.CharField(max_length=150)
    submitted = models.OneToOneField(
        "ProposalRevision", null=True, on_delete=models.PROTECT
    )
    document = models.JSONField(default=list)
    summary = models.TextField()
    created = models.DateTimeField(auto_now_add=True)


class Artifact(models.Model):
    class Collection(models.TextChoices):
        SOURCE = "source", "Source"
        WORKSHOP = "workshop", "Workshop"

    class Kind(models.TextChoices):
        NOTE = "note", "Explanation or notes"
        LATEX = "latex", "LaTeX"
        PDF = "pdf", "PDF"
        LEAN = "lean", "Lean"
        REFERENCE = "reference", "Bibliographic entry or link"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT)
    collection = models.CharField(max_length=12, choices=Collection.choices)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    collaborators = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")
    parent = models.ForeignKey("Version", null=True, blank=True, on_delete=models.PROTECT, related_name="forks")
    locked = models.BooleanField(default=False)
    hidden = models.BooleanField(default=False)


class Version(models.Model):
    artifact = models.ForeignKey(Artifact, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    depositor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    title = models.CharField(max_length=240)
    creators = models.CharField(max_length=360)
    description = models.TextField()
    rights = models.TextField()
    reuse = models.BooleanField(default=False)
    change_note = models.CharField(max_length=240, blank=True)
    date_label = models.CharField(max_length=80, blank=True)
    citation = models.TextField(blank=True)
    origin = models.CharField(max_length=300, blank=True)
    external_url = models.URLField(max_length=500, blank=True)
    commit = models.CharField(max_length=40, blank=True)
    formalization = models.JSONField(default=dict)
    passages = models.JSONField(default=list)
    related = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    relation = models.CharField(max_length=40, blank=True)
    hidden = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["artifact", "number"], name="one_artifact_version_number")
        ]


class Attachment(models.Model):
    version = models.ForeignKey(Version, on_delete=models.PROTECT, related_name="files")
    path = models.CharField(max_length=240)
    key = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    size = models.PositiveIntegerField()
    media_type = models.CharField(max_length=100)
    digest = models.CharField(max_length=64)


class Proposal(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CHANGES = "changes", "Changes requested"
        CLOSED = "closed", "Closed"
        WITHDRAWN = "withdrawn", "Withdrawn"
        INTEGRATED = "integrated", "Integrated"

    project = models.ForeignKey(Project, on_delete=models.PROTECT)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    passage = models.SlugField(max_length=80)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    current = models.ForeignKey(
        "ProposalRevision", null=True, on_delete=models.PROTECT, related_name="+"
    )
    locked = models.BooleanField(default=False)


class ProposalRevision(models.Model):
    proposal = models.ForeignKey(Proposal, on_delete=models.PROTECT, related_name="revisions")
    base = models.ForeignKey(Edition, on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    replacement = models.TextField()
    explanation = models.TextField()
    author_name = models.CharField(max_length=150)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proposal", "number"], name="one_proposal_revision_number")
        ]


class Evidence(models.Model):
    class Use(models.TextChoices):
        QUOTATION = "quotation", "Quotation"
        ADAPTATION = "adaptation", "Adaptation"
        REFERENCE = "reference", "Reference"
        VERIFICATION = "verification", "Verification"

    revision = models.ForeignKey(ProposalRevision, on_delete=models.PROTECT, related_name="evidence")
    version = models.ForeignKey(Version, on_delete=models.PROTECT)
    use = models.CharField(max_length=12, choices=Use.choices)


class Review(models.Model):
    revision = models.ForeignKey(ProposalRevision, on_delete=models.PROTECT, related_name="reviews")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=150)
    assessment = models.CharField(max_length=32)
    rationale = models.TextField()
    created = models.DateTimeField(auto_now_add=True)


class Comment(models.Model):
    artifact = models.ForeignKey(Artifact, null=True, on_delete=models.PROTECT)
    revision = models.ForeignKey(ProposalRevision, null=True, on_delete=models.PROTECT)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=150)
    body = models.TextField()
    hidden = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(artifact__isnull=False, revision__isnull=True)
                | Q(artifact__isnull=True, revision__isnull=False),
                name="one_comment_target",
            )
        ]


class Flag(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT)
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    target_type = models.CharField(max_length=24)
    target_id = models.CharField(max_length=40)
    reason = models.TextField()
    created = models.DateTimeField(auto_now_add=True)
    resolved = models.DateTimeField(null=True)


class Event(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=40)
    target = models.CharField(max_length=100)
    reason = models.TextField()
    account = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    edition = models.ForeignKey(Edition, null=True, on_delete=models.PROTECT)
    proposal_revision = models.ForeignKey(ProposalRevision, null=True, on_delete=models.PROTECT)
    private = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)


class Release(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT)
    tag = models.SlugField(max_length=40)
    edition = models.ForeignKey(Edition, on_delete=models.PROTECT)
    manifest = models.JSONField()
    editor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "tag"], name="one_project_release_tag")
        ]
