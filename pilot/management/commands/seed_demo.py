from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from pilot import content
from pilot.common import event, name
from pilot.models import Appointment, Artifact, Edition, Project, Version

PASSWORD = "chord-demo-2026"
TITLE = "The tracial joint spectral measure via the logarithmic mean and the perspective function"
ACCOUNTS = {
    "demo-director": "Morgan Vale",
    "demo-editor": "Ari Lark",
    "demo-reviewer": "Noor Alder",
    "demo-moderator": "Quinn Moss",
    "demo-author": "Ira Reed",
    "demo-lean": "Ren Fen",
    "demo-other-editor": "Sol Briar",
}


def passage(anchor, kind, title, body, section="The chord calculation", citations=None):
    return {"id": anchor, "kind": kind, "title": title, "section": section,
            "body": body, "citations": citations or [], "credits": []}


class Command(BaseCommand):
    help = "Seed the fictional local TJSM demonstration and an isolation project."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo seeding requires CM_DEBUG=1.")
        if Project.objects.filter(pk__in=["tjsm", "isolation"]).exists():
            self.stdout.write("Demo project identifiers are already in use. Existing data was preserved.")
            return
        users = get_user_model().objects
        if users.filter(username__in=ACCOUNTS).exists():
            raise CommandError("A fictional demo username already exists. Use a separate CM_STATE_DIR.")
        accounts = {key: users.create_user(key, password=PASSWORD, first_name=display)
                    for key, display in ACCOUNTS.items()}
        project = Project.objects.create(
            pk="tjsm", short_title="TJSM", title=TITLE,
            policy=("Local demonstration using fictional accounts. The editor records the origin, "
                    "permission and credit for integrated text. Mathematical review is advisory. "
                    "Workshop deposits retain their own history. Report material privately to a moderator."),
        )
        isolation = Project.objects.create(
            pk="isolation", short_title="ISOLATION", title="Isolation test project",
            policy="Local fixture for testing project-specific appointments.",
        )
        for target, login, role in [
            (project, "demo-director", "director"), (project, "demo-editor", "editor"),
            (project, "demo-reviewer", "reviewer"), (isolation, "demo-other-editor", "director"),
            (isolation, "demo-other-editor", "editor"),
        ]:
            actor = accounts["demo-director"] if target == project else accounts["demo-other-editor"]
            appointed = accounts[login]
            Appointment.objects.create(project=target, account=appointed, role=role, granted_by=actor)
            event(target, actor, "appointment-grant", role, "Fictional local fixture.", account=appointed)
        editor = accounts["demo-editor"]
        source = Artifact.objects.create(project=project, collection="source", owner=editor, kind="reference")
        citation = Version.objects.create(
            artifact=source, number=1, depositor=editor, creators="Common Measure demo fixture",
            title="TJSM pilot example", description="Self-contained example supplied for the local pilot.",
            rights="Demonstration citation only.", citation="Common Measure, TJSM pilot example",
            origin="Local implementation brief", date_label="10 December 2026", passages=["chord-cauchy"],
        )
        workshop = Artifact.objects.create(
            project=project, collection="workshop", owner=accounts["demo-author"], kind="note"
        )
        Version.objects.create(
            artifact=workshop, number=1, depositor=accounts["demo-author"],
            title="Where symmetry enters", creators="Ira Reed",
            description="Sample workshop note. Reflection across the midpoint sends q to 1 − q.",
            rights="Fictional demonstration note. Citation only.", passages=["chord-cauchy"],
        )
        document = [
            passage("chord-cauchy", "lemma", "Two measures on one chord",
                    r"Sample passage. For real \(a<b\), set \(c_q=(1-q)a+qb\). For \(z>b\), "
                    r"the uniform chord measure has Cauchy transform given by [[uniform-cauchy]]. "
                    r"Here \(\mathsf L(x,y)=(x-y)/(\log x-\log y)\) has its continuous diagonal value.",
                    citations=[content.evidence_item(citation, "reference")]),
            passage("uniform-cauchy", "equation", "Uniform chord transform",
                    r"\[ C_{a,b}(z)=\int_0^1\frac{dq}{z-c_q}"
                    r"=\frac{\log(z-a)-\log(z-b)}{b-a}"
                    r"=\frac{1}{\mathsf L(z-a,z-b)}. \]"),
            passage("chord-proof", "prose", "Uniform mass",
                    r"The change of variable \(u=(1-q)a+qb\) gives \(du=(b-a)dq\). "
                    r"Integrating \((z-u)^{-1}\) from \(a\) to \(b\) yields [[uniform-cauchy]]."),
            passage("chord-harmonic", "prose", "Harmonic representation",
                    r"As a stated input, assume that a symmetric probability measure \(\nu\) represents "
                    r"the logarithmic mean by \(\mathsf L(x,y)=\int_0^1((1-q)/x+q/y)^{-1}\,d\nu(q)\). "
                    r"Write \(C^\nu_{a,b}(z)=\int_0^1(z-c_q)^{-1}\,d\nu(q)\). "
                    r"The relation to the uniform transform follows from the harmonic representation.",
                    section="The harmonic representation"),
            passage("harmonic-identity", "equation", "Reciprocal transform",
                    r"\[ \frac{1}{C_{a,b}(z)}=(z-a)(z-b)\,C^\nu_{a,b}(z). \]",
                    section="The harmonic representation"),
        ]
        content.validate(document)
        project.current = Edition.objects.create(project=project, editor=editor, editor_name=name(editor),
            document=document, summary="Initial sample passage and proof fragment.")
        project.save(update_fields=["current"])
        other_editor = accounts["demo-other-editor"]
        isolation.current = Edition.objects.create(project=isolation, editor=other_editor,
            editor_name=name(other_editor), summary="Initial isolation fixture.", document=[
                passage("isolation-example", "prose", "Isolation example", "This is a separate project.",
                        section="Isolation")
            ])
        isolation.save(update_fields=["current"])
        self.stdout.write("Created fictional TJSM and isolation fixtures.")
