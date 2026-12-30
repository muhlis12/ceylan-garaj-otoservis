from django.urls import path
from django.contrib.auth import views as auth_views
from .views import logout_get, RoleBasedLoginView, no_access

urlpatterns = [
    path("login/", RoleBasedLoginView.as_view(template_name="accounts/login.html"), name="login"),
    path("no-access/", no_access, name="no_access"),

    # POST logout (Django default)
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),

    # ✅ GET logout (bizim yazdığımız kesin çözüm)
    path("logout-get/", logout_get, name="logout_get"),
]
