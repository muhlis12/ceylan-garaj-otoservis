from django.db import migrations
def forwards(apps,schema_editor):
    WorkOrder=apps.get_model("workorders","WorkOrder")
    WorkOrder.objects.filter(status="IN_PROGRESS",worker_finished_at__isnull=False,finished_at__isnull=True,is_paid=False).update(status="WAITING_ADMIN")
class Migration(migrations.Migration):
    dependencies=[("workorders","0007_workorder_followup_date_workorder_warranty_note_and_more")]
    operations=[migrations.RunPython(forwards,migrations.RunPython.noop)]
