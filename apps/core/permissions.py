from functools import wraps
from django.conf import settings
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from .models import Branch, BranchMembership

ADMIN_ROLES = (BranchMembership.ROLE_ADMIN, BranchMembership.ROLE_MANAGER)
WORKER_ROLES = (BranchMembership.ROLE_TECH, BranchMembership.ROLE_WASH)


def available_branches(user):
    if not user.is_authenticated or not user.is_active:
        return Branch.objects.none()
    if user.is_superuser:
        return Branch.objects.filter(is_active=True).order_by("id")
    return Branch.objects.filter(is_active=True, branchmembership__user=user,
                                branchmembership__is_active=True).distinct().order_by("id")


def resolve_access(request):
    """Membership is the single source of branch-level authorization."""
    if hasattr(request, "_branch_access"):
        return request._branch_access
    user = request.user
    branches = available_branches(user)
    bid = request.session.get("active_branch_id")
    branch = branches.filter(pk=bid).first() if bid else None
    if not branch:
        branch = branches.first()
    if branch:
        request.session["active_branch_id"] = branch.pk
    else:
        request.session.pop("active_branch_id", None)
    role = None
    if branch:
        role = BranchMembership.ROLE_ADMIN if user.is_superuser else (
            BranchMembership.objects.filter(user=user, branch=branch, is_active=True)
            .values_list("role", flat=True).first())
    request._branch_access = (branch, role)
    return request._branch_access


def is_admin_request(request):
    return resolve_access(request)[1] in ADMIN_ROLES


def is_worker_request(request):
    return resolve_access(request)[1] in WORKER_ROLES


def home_url(request):
    if is_worker_request(request):
        return "/workorders/my/"
    if is_admin_request(request):
        return "/"
    if request.user.is_superuser:
        return "/admin/"
    return "/accounts/no-access/"


def role_required(predicate):
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect(settings.LOGIN_URL)
            if not predicate(request):
                return HttpResponseForbidden("Bu işlem için yetkiniz yok.")
            return view(request, *args, **kwargs)
        return wrapped
    return decorate


admin_required = role_required(is_admin_request)
worker_required = role_required(is_worker_request)
