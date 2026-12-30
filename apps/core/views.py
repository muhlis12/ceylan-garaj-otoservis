from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.shortcuts import redirect, render, get_object_or_404
from django.utils import timezone
from django.http import JsonResponse

User = get_user_model()

from .models import Branch, BranchMembership
from apps.workorders.models import WorkOrder
from apps.tirehotel.models import TireHotelEntry
from apps.customers.models import Vehicle

from .permissions import admin_required, available_branches, resolve_access, home_url
from django.views.decorators.http import require_POST
from django.db import transaction
from django.http import HttpResponseForbidden
from .audit import record
from datetime import timedelta
from .forms import AdminUserCreateForm, AdminUserUpdateForm


@login_required
def dashboard(request):
    """Gelen siraya gore 'Acik' isleri gosterir."""
    active_branch, _ = resolve_access(request)
    branches = available_branches(request.user)
    qs_work = WorkOrder.objects.filter(branch=active_branch).order_by("status", "created_at")
    qs_tire = TireHotelEntry.objects.filter(branch=active_branch).order_by("-created_at")

    today = timezone.localdate()
    work_today = qs_work.filter(created_at__date=today).count()
    open_work = qs_work.exclude(status=WorkOrder.STATUS_DONE).count()
    tire_active = qs_tire.filter(is_active=True).count()

    from apps.inventory.models import Part
    from apps.inventory.services import get_stock
    from django.db.models import Sum, Count
    due = qs_work.filter(status=WorkOrder.STATUS_DONE, followup_date__isnull=False, followup_date__lte=today+timedelta(days=7)).order_by("followup_date")[:20]
    low = sum(1 for p in Part.objects.filter(branch=active_branch,is_active=True) if get_stock(active_branch.pk,p.pk)<=p.min_stock)
    unpaid = qs_work.filter(status=WorkOrder.STATUS_DONE,is_paid=False).aggregate(v=Sum("grand_total"))["v"] or 0
    kalfa = qs_work.filter(worker_finished_at__date=today).exclude(worker_finished_by_name="").values("worker_finished_by_name").annotate(count=Count("id")).order_by("-count")
    ctx = {
        "waiting_admin":qs_work.filter(status=WorkOrder.STATUS_WAITING_ADMIN).count(), "due":due, "low_stock":low,"unpaid":unpaid,"kalfa":kalfa,
        "branches": branches,
        "active_branch": active_branch,
        "work_today": work_today,
        "open_work": open_work,
        "tire_active": tire_active,
    }
    return render(request, "base/dashboard.html", ctx)


@login_required
@require_POST
def switch_branch(request, branch_id):
    if not available_branches(request.user).filter(pk=branch_id).exists():
        return HttpResponseForbidden("Bu şubeye erişemezsiniz.")
    request.session["active_branch_id"] = branch_id
    if hasattr(request, "_branch_access"):
        del request._branch_access
    return redirect(home_url(request))


def pwa_manifest(request):
    # Basit manifest; renkleri istersen siyah-kirmizi-beyaz uyarladik.
    from django.http import JsonResponse

    data = {
        "name": "OtoServis Pro",
        "short_name": "OtoServis",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#000000",
        "theme_color": "#b00020",
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
        ],
    }
    return JsonResponse(data)


def pwa_service_worker(request):
    from django.http import HttpResponse

    js = """
self.addEventListener('install', (event) => {
  self.skipWaiting();
});

self.addEventListener('fetch', (event) => {
  // Network-first basit strateji
  event.respondWith(fetch(event.request).catch(() => caches.match(event.request)));
});
"""
    return HttpResponse(js, content_type="application/javascript")


@login_required
def api_plate_search(request):
    """Plaka hizli arama.

    Web UI icin basit autocomplete endpointi.
    GET /api/plates/search/?q=06ABC123
    """

    branch_id = request.session.get("active_branch_id")
    q = (request.GET.get("q") or "").strip().upper()
    if not branch_id or len(q) < 2:
        return JsonResponse({"items": []})

    qs = Vehicle.objects.filter(branch_id=branch_id, plate__icontains=q).select_related("customer")
    items = []
    for v in qs.order_by("plate")[:10]:
        items.append(
            {
                "id": v.id,
                "plate": v.plate,
                "customer_name": v.customer.full_name if v.customer else "",
                "customer_phone": v.customer.phone if v.customer else "",
            }
        )
    return JsonResponse({"items": items})



@admin_required
def users_list(request):
    q = (request.GET.get("q") or "").strip()
    qs = BranchMembership.objects.filter(branch_id=request.session["active_branch_id"]).select_related("user").order_by("user__username")
    if q:
        qs = qs.filter(user__username__icontains=q)
    return render(request, "core/users_list.html", {"memberships": qs, "q": q})

@admin_required
@transaction.atomic
def user_create(request):
    form = AdminUserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        u = form.save()
        BranchMembership.objects.create(user=u, branch_id=request.session["active_branch_id"], role=form.cleaned_data["branch_role"])
        record(request,"Kullanıcı oluşturuldu",u.pk)
        messages.success(request, "Kullanıcı ve şube yetkisi oluşturuldu.")
        return redirect("/users/")
    return render(request, "core/user_form.html", {"form": form, "mode": "create"})

@admin_required
@transaction.atomic
def user_edit(request, user_id):
    membership = get_object_or_404(BranchMembership.objects.select_related("user"), user_id=user_id, branch_id=request.session["active_branch_id"])
    u = membership.user
    # Passwords and account activation are global: do not let one branch control shared/system accounts.
    if u.is_superuser or u.pk == request.user.pk or (not request.user.is_superuser and BranchMembership.objects.filter(user=u).exclude(pk=membership.pk).exists()):
        return HttpResponseForbidden("Bu hesap yalnızca sistem yöneticisi tarafından düzenlenebilir.")
    form = AdminUserUpdateForm(request.POST or None, instance=u, initial={"branch_role": membership.role})
    if request.method == "POST" and form.is_valid():
        updated = form.save(commit=False)
        if form.cleaned_data.get("new_password1"):
            updated.set_password(form.cleaned_data["new_password1"])
        updated.save()
        membership.role = form.cleaned_data["branch_role"]
        membership.is_active = updated.is_active
        membership.save(update_fields=["role", "is_active"])
        record(request,"Kullanıcı güncellendi",u.pk)
        messages.success(request, "Kullanıcı güncellendi.")
        return redirect("/users/")
    return render(request, "core/user_form.html", {"form": form, "mode": "edit", "user_obj": u})

@admin_required
def branch_brand(request):
    from .forms import BranchBrandForm
    from django.core.files.base import ContentFile
    from PIL import Image
    from io import BytesIO
    branch,_=resolve_access(request)
    form=BranchBrandForm(request.POST or None,request.FILES or None,instance=branch)
    if request.method=="POST" and form.is_valid():
        obj=form.save(commit=False)
        if request.FILES.get("receipt_logo"):
            img=Image.open(request.FILES["receipt_logo"])
            img.thumbnail((1000,1000))
            buf=BytesIO()
            img.convert("RGBA").save(buf,format="PNG")
            obj.receipt_logo.save(f"branch_{branch.pk}.png",ContentFile(buf.getvalue()),save=False)
        obj.save()
        messages.success(request,"İşletme fiş ve logo ayarları kaydedildi.")
        return redirect("branch_brand")
    return render(request,"core/branch_brand.html",{"form":form})

@admin_required
def audit_list(request):
    from .models import AuditEvent
    events=AuditEvent.objects.filter(branch_id=request.session["active_branch_id"]).select_related("actor")[:500]
    return render(request,"core/audit_list.html",{"events":events})
