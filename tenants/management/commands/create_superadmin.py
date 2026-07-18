import getpass
from django.core.management.base import BaseCommand, CommandError
from tenants.models import PlatformUser


class Command(BaseCommand):
    help = "Create an OyaTalk super admin account"

    def add_arguments(self, parser):
        parser.add_argument("--email",     type=str)
        parser.add_argument("--name",      type=str)
        parser.add_argument("--password",  type=str)
        parser.add_argument("--noinput",   action="store_true")

    def handle(self, *args, **options):
        email    = options.get("email")
        name     = options.get("name")
        password = options.get("password")
        noinput  = options.get("noinput")

        if not noinput:
            if not email:
                email = input("Email address: ").strip()
            if not name:
                name = input("Full name: ").strip()
            if not password:
                password = getpass.getpass("Password: ")
                confirm  = getpass.getpass("Password (confirm): ")
                if password != confirm:
                    raise CommandError("Passwords do not match.")

        if not email or not name or not password:
            raise CommandError("--email, --name, and --password are required with --noinput.")

        if PlatformUser.objects.filter(email=email).exists():
            raise CommandError(f"A user with email '{email}' already exists.")

        user = PlatformUser(role="superadmin", full_name=name, email=email)
        user.set_password(password)
        user.save()

        self.stdout.write(self.style.SUCCESS(
            f"Super admin created: {name} <{email}>"
        ))
