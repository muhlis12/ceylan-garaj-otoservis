from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from .permissions import resolve_access, is_admin_request, home_url

class WorkerLockdownMiddleware:
    """Protect every business route, not just visible menu links."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if path in ("/accounts/login/", "/accounts/logout/", "/accounts/logout-get/",
                    "/accounts/no-access/", "/pwa/manifest.json", "/pwa/sw.js") or path.startswith(settings.STATIC_URL) or path.startswith(settings.MEDIA_URL + "branch_logos/"):
            return self.get_response(request)
        # Django administration is a separate, superuser-only setup facility.
        if path.startswith("/admin/"):
            if request.user.is_authenticated and not request.user.is_superuser:
                return HttpResponseForbidden("Yönetim konsolu sadece sistem yöneticisine açıktır.")
            return self.get_response(request)
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
        branch, role = resolve_access(request)
        if not branch or not role:
            return redirect(home_url(request)) if request.method in ("GET", "HEAD") else HttpResponseForbidden("Şube yetkiniz yok.")
        if not is_admin_request(request):
            allowed = path == "/workorders/my/" or path.startswith("/workorders/my/") or path.startswith("/switch-branch/")
            if not allowed:
                return redirect("/workorders/my/") if request.method in ("GET", "HEAD") else HttpResponseForbidden("Bu işlem sadece yöneticiye açıktır.")
        response = self.get_response(request)
        # Prevent browser/PWA caching of private customer records.
        response["Cache-Control"] = "private, no-store"
        return response
