from django.db import migrations
from django.conf import settings

def forwards(apps, schema_editor):
    Branch = apps.get_model("core", "Branch")
    Membership = apps.get_model("core", "BranchMembership")
    User = apps.get_model("accounts", "User")
    ids = list(Branch.objects.filter(is_active=True).values_list("id", flat=True)[:2])
    # Only recover known group-only users in a genuinely single-branch installation.
    # Multi-branch assignments and explicitly inactive memberships must be reviewed manually.
    if len(ids) != 1:
        return
    for u in User.objects.filter(is_active=True, is_superuser=False):
        if Membership.objects.filter(user_id=u.pk).exists():
            continue
        names = set(n.casefold() for n in u.groups.values_list("name", flat=True))
        admin = getattr(settings, "ROLE_ADMIN_GROUP", "ADMIN").casefold() in names
        worker = getattr(settings, "ROLE_WORKER_GROUP", "USTA").casefold() in names
        if admin != worker:
            Membership.objects.create(user_id=u.pk, branch_id=ids[0], role="ADMIN" if admin else "TECH")

class Migration(migrations.Migration):
    dependencies = [("core","0001_initial")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
