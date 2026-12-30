from django.contrib.auth import logout
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST, require_GET
from django.contrib.auth.views import LoginView
from django.contrib.auth.decorators import login_required
from apps.core.permissions import home_url

class RoleBasedLoginView(LoginView):
    def get_success_url(self):
        return home_url(self.request)

@require_POST
def logout_get(request):
    logout(request)
    return redirect("/accounts/login/")

@login_required
@require_GET
def no_access(request):
    return render(request, "accounts/no_access.html", status=403)
