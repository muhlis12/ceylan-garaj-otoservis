from .models import AuditEvent

def record(request,event,target=""):
    AuditEvent.objects.create(branch_id=request.session["active_branch_id"],actor=request.user,event=event,target=str(target)[:80])
