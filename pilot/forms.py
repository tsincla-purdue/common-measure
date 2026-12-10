import re
from urllib.parse import urlsplit

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

from .common import available_versions, model_choice
from .files import prepare_paths
from .content import KINDS, check_text, validate_math
from .models import Appointment, Artifact, Evidence


def area(label, size=10000, required=True, rows=4, **kwargs):
    return forms.CharField(label=label, max_length=size, required=required,
                           widget=kwargs.pop("widget", forms.Textarea(attrs={"rows": rows})), **kwargs)


def hidden_int():
    return forms.IntegerField(min_value=1, widget=forms.HiddenInput)


class ReasonForm(forms.Form):
    reason = area("Reason", 2000)


class RoleForm(ReasonForm):
    username = forms.CharField(label="Account username", max_length=150)
    role = forms.ChoiceField(choices=Appointment.Role.choices)
    change = forms.ChoiceField(choices=[("grant", "Appoint"), ("revoke", "Remove appointment")])
    confirm = forms.BooleanField(label="Confirm appointment change")
    field_order = ["username", "role", "change", "reason", "confirm"]


class PolicyForm(forms.Form):
    policy = area("Editorial policy", 4000)
    reason = area("Reason for the change", 2000)


class VersionChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return model_choice(obj)


class MultiFiles(forms.ClearableFileInput):
    allow_multiple_selected = True


class Uploads(forms.FileField):
    widget = MultiFiles(attrs={"data-files": "", "accept": ".txt,.md,.tex,.bib,.pdf,.lean"})

    def clean(self, data, initial=None):
        if not data:
            return []
        if len(data) > settings.CM_MAX_FILES:
            raise ValidationError("Too many files.")
        clean_file = super().clean
        files = [clean_file(item, initial) for item in data]
        for file in files:
            if file.size > settings.CM_MAX_FILE_BYTES:
                raise ValidationError("A file exceeds the configured per-file limit.")
        return files


class DepositForm(forms.Form):
    kind = forms.ChoiceField(choices=Artifact.Kind.choices, widget=forms.Select(attrs={"data-deposit-kind": ""}))
    title = forms.CharField(max_length=240)
    creators = forms.CharField(max_length=360)
    description = area("Explanation", 12000, rows=3, help_text=r"Use \(…\) for inline math and \[…\] for equations.")
    rights = area("Rights statement", 3000, rows=2)
    reuse = forms.BooleanField(label="I have authorization to permit adaptation and reproduction",
                               required=False)
    change_note = forms.CharField(max_length=240, required=False)
    date_label = forms.CharField(label="Date, if known", max_length=80, required=False)
    citation = area("Bibliographic citation", 2000, required=False)
    origin = forms.CharField(max_length=300, required=False)
    external_url = forms.URLField(label="External HTTPS or HTTP link", max_length=500, required=False,
                                   assume_scheme="https")
    commit = forms.CharField(label="Full external repository commit", max_length=40, required=False,
        validators=[RegexValidator(r"\A[0-9a-fA-F]{40}\Z", "Enter a full 40-digit hexadecimal commit.")])
    passages = forms.MultipleChoiceField(label="Passages (optional)", required=False,
                                         widget=forms.SelectMultiple(attrs={"size": 2}))
    related = VersionChoice(queryset=None, label="Related exact version", required=False)
    relation = forms.ChoiceField(label="Relationship", choices=[
        ("", "Choose if linking a version"), ("explains", "Explains"), ("extends", "Extends"),
        ("formalizes", "Partial formalization of"), ("checks", "Check report for"),
        ("supersedes", "Supersedes"), ("related", "Related to"),
    ], required=False)
    archive_authorized = forms.BooleanField(label="I have permission to archive this source copy", required=False)
    files = Uploads(required=False, help_text="Select files, or upload a folder below to retain paths.")
    paths = area("Relative paths (one per file, in upload order)", 3000, required=False, rows=2,
                 widget=forms.Textarea(attrs={"rows": 2, "data-paths": ""}))
    theorem = area("Stated theorem or scope", 3000, required=False)
    toolchain = forms.CharField(label="Lean toolchain", max_length=200, required=False)
    dependency = forms.CharField(label="Dependency revision", max_length=200, required=False)
    assumptions = area("Assumptions", 3000, required=False)
    gaps = area("Known gaps", 3000, required=False)
    report = area("Check report and optional evidence", 4000, required=False,
                  help_text="A depositor statement about the exact scope above.")

    def __init__(self, *args, project, source=False, appending=False, related_note=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["passages"].choices = [
            (item["id"], item.get("title") or item["id"])
            for item in (project.current.document if project.current else []) if item["kind"] != "notice"
        ]
        self.fields["related"].queryset = available_versions(project)
        self.source = source
        self.appending = appending
        if source:
            self.fields["description"].label = "Description"
            self.fields["description"].help_text = ""
            self.fields["origin"].required = True
            self.fields["citation"].required = True
        else:
            self.fields.pop("archive_authorized")

        if appending:
            self.fields.pop("kind")
        if related_note:
            self.fields.pop("related")
            self.fields.pop("relation")
            self.fields["kind"].choices = [("note", Artifact.Kind.NOTE.label)]

    def sections(self):
        groups = [
            ("files", "Files and links", ("files", "paths", "external_url", "commit", "archive_authorized")),
            ("sources", "Sources and relationships", ("date_label", "origin", "citation", "related", "relation")),
            ("formalization", "Formalization and check report",
             ("theorem", "toolchain", "dependency", "assumptions", "gaps", "report")),
        ]
        lean = self["kind"].value() == "lean" if "kind" in self.fields else self.initial.get("kind") == "lean"
        for key, title, names in groups:
            fields = [self[field] for field in names if field in self.fields]
            expanded = any(field.errors or field.value() for field in fields)
            if self.is_bound and key == "files" and self.files:
                expanded = True
            yield {"key": key, "title": title, "fields": fields,
                   "open": expanded or (self.source and key == "sources") or (lean and key == "formalization")}

    def clean_description(self):
        body = self.cleaned_data["description"]
        if not self.source:
            check_text(body, references=False)
            validate_math([{"id": "Explanation", "body": body}])
        return body

    def clean_external_url(self):
        url = self.cleaned_data["external_url"]
        if url and (not re.match(r"^https?://", url, re.I) or urlsplit(url).username is not None):
            raise ValidationError("Use an HTTP or HTTPS link.")
        return url

    def clean(self):
        data = super().clean()
        if self.source and data.get("files") and not data.get("archive_authorized"):
            self.add_error("archive_authorized", "Confirm permission for a local archived copy.")
        if data.get("commit") and not data.get("external_url"):
            self.add_error("commit", "A pinned commit requires a repository URL.")
        if data.get("report") and not data.get("theorem"):
            self.add_error("theorem", "A check report requires an exact theorem or scope.")
        if bool(data.get("related")) != bool(data.get("relation")):
            self.add_error("relation", "Choose both a related version and its relationship.")
        if "files" in data and "paths" in data:
            try:
                data["upload_paths"] = prepare_paths(data["files"], data["paths"])
            except ValidationError as error:
                self.add_error("paths", error)
        return data


class EvidenceFields(forms.Form):
    def __init__(self, *args, project, pinned=(), slots=3, **kwargs):
        super().__init__(*args, **kwargs)
        self.slots = max(slots, len(pinned))
        for index in range(self.slots):
            self.fields[f"evidence_{index}"] = VersionChoice(
                queryset=available_versions(project), required=False, label=f"Exact evidence version {index + 1}"
            )
            self.fields[f"use_{index}"] = forms.ChoiceField(
                choices=[("", "Choose if evidence is selected"), *Evidence.Use.choices],
                required=False, label=f"Use of evidence {index + 1}"
            )
        for index, (version, use) in enumerate(pinned):
            self.initial.update({f"evidence_{index}": version, f"use_{index}": use})

    def clean(self):
        data = super().clean()
        evidence = []
        seen = set()
        for index in range(self.slots):
            version, use = data.get(f"evidence_{index}"), data.get(f"use_{index}")
            if bool(version) != bool(use):
                self.add_error(f"use_{index}", "Choose both a version and its use.")
            elif version:
                pair = (version.pk, use)
                if pair in seen:
                    self.add_error(f"use_{index}", "This evidence and use are already listed.")
                else:
                    evidence.append((version, use))
                    seen.add(pair)
        data["evidence"] = evidence
        return data


class PassageText(forms.Form):
    replacement = area("Passage text", 20000, rows=8, help_text=(
        r"Plain text. Use \(…\) and \[…\] for math, and [[stable-anchor]] for references."
    ))

    def clean_replacement(self):
        value = self.cleaned_data["replacement"]
        check_text(value)
        return value


class ProposalForm(PassageText, EvidenceFields):
    base = hidden_int()
    expected = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    explanation = area("Explanation", 4000)


class EditForm(PassageText, EvidenceFields):
    base = hidden_int()
    title = forms.CharField(label="Passage label", max_length=240, required=False)
    section = forms.CharField(max_length=150)
    kind = forms.ChoiceField(choices=KINDS)
    position = forms.IntegerField(label="Position in the manuscript", min_value=1)
    summary = area("Change summary", 2000)
    attribution = forms.CharField(max_length=360, required=False,
        help_text="Credit any additional contributors to this edit.")
    field_order = ["base", "section", "title", "kind", "position", "replacement", "summary", "attribution"]


class NewPassageForm(EditForm):
    anchor = forms.SlugField(max_length=80, label="Stable anchor")
    field_order = ["base", "anchor", *EditForm.field_order[1:]]


class DecisionForm(ReasonForm):
    base = hidden_int()
    expected = hidden_int()
    replacement = area("Editor’s replacement", 20000, required=False, rows=6,
                       help_text="Leave blank to adopt the exact submitted paragraph.")
    action = forms.ChoiceField(choices=[
        ("integrate", "Integrate"), ("changes", "Request changes"), ("closed", "Close"),
    ])
    field_order = ["action", "replacement", "reason"]


class ReviewForm(forms.Form):
    assessment = forms.ChoiceField(choices=[
        ("supports", "Supports integration"), ("changes", "Revisions advised"), ("concern", "Concern")
    ])
    rationale = area("Rationale", 4000)


class ReleaseForm(forms.Form):
    base = hidden_int()
    tag = forms.RegexField(regex=r"\A[0-9A-Za-z]+(?:[._-][0-9A-Za-z]+)*\Z", max_length=40,
                           label="Release identifier")
    confirm = forms.BooleanField(label="Freeze this edition and its manifest")


class CommentForm(forms.Form):
    body = area("Comment", 4000)
