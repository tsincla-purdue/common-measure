from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from pilot.common import event
from pilot.models import Appointment, Project


class Command(BaseCommand):
    help = "Assign the initial director and editor appointments to an existing local account."

    def add_arguments(self, parser):
        parser.add_argument("project")
        parser.add_argument("username")

    @transaction.atomic
    def handle(self, *args, **options):
        project = Project.objects.filter(pk=options["project"]).first()
        user = get_user_model().objects.filter(username=options["username"], is_active=True).first()
        if not project or not user:
            raise CommandError("Use an existing project and active account.")
        if Appointment.objects.filter(project=project, role="director", ended__isnull=True).exists():
            raise CommandError("Use project administration once a director is appointed.")
        for role in ("director", "editor"):
            appointment, created = Appointment.objects.get_or_create(
                project=project, role=role, account=user, ended__isnull=True,
                defaults={"granted_by": user},
            )
            if created:
                event(project, user, "appointment-grant", role, "Local founder bootstrap.", account=user)
        self.stdout.write(f"Founding appointments recorded for {user.username}.")
