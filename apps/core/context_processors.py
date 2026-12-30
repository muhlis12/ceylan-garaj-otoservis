from .permissions import available_branches, resolve_access, ADMIN_ROLES, WORKER_ROLES

def active_branch(request):
    if not request.user.is_authenticated:
        return {"active_branch": None, "active_branch_id": None, "can_manage": False, "can_work": False}
    branch, role = resolve_access(request)
    admin = role in ADMIN_ROLES
    worker = role in WORKER_ROLES
    return {"active_branch": branch, "active_branch_id": branch.pk if branch else None,
            "active_role": role, "can_manage": admin, "can_work": admin or worker,
            "is_admin_user": admin, "is_worker_user": worker,
            "available_branches": available_branches(request.user)}
