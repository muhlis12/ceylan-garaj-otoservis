from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.db import transaction
from django.views.decorators.http import require_GET
from django.http import JsonResponse
from django.db import models, IntegrityError
from django.core.exceptions import ValidationError
from apps.core.validation import number
from apps.core.audit import record
from apps.core.permissions import admin_required
from . import workorder_services

from apps.core.models import Branch
from .models import Part, StockMove
from .services import get_stock
from apps.workorders.models import WorkOrder
from .models import Part, StockMove, WorkOrderPart





def _get_branch(request):
    branch_id = request.session.get("active_branch_id")
    if not branch_id:
        return None
    return Branch.objects.filter(id=branch_id).first()


@admin_required
def parts_list(request):
    branch = _get_branch(request)
    if not branch:
        messages.error(request, "Aktif şube seçili değil.")
        return redirect("/")

    parts = Part.objects.filter(branch=branch, is_active=True).order_by("name")
    rows = []
    for p in parts:
        rows.append({
            "obj": p,
            "stock": get_stock(branch.id, p.id),
        })

    return render(request, "inventory/parts_list.html", {
        "rows": rows,
        "branch": branch,
    })


@admin_required
@transaction.atomic
def part_create(request):
    branch = _get_branch(request)
    if not branch:
        messages.error(request, "Aktif şube seçili değil.")
        return redirect("/inventory/parts/")

    if request.method != "POST":
        return redirect("/inventory/parts/")

    name = (request.POST.get("name") or "").strip()
    sku = (request.POST.get("sku") or "").strip()
    barcode = (request.POST.get("barcode") or "").strip()
    brand = (request.POST.get("brand") or "").strip()
    unit = (request.POST.get("unit") or "adet").strip()

    try:
        sale_price=number(request.POST.get("sale_price") or "0",label="Satış")
        cost_price=number(request.POST.get("cost_price") or "0",label="Maliyet")
        min_stock=number(request.POST.get("min_stock") or "0",label="Minimum stok")
    except ValidationError as e:
        messages.error(request," ".join(e.messages))
        return redirect("/inventory/parts/")
    if sku and Part.objects.filter(branch=branch,sku=sku).exists():
        messages.error(request,"Bu ürün kodu zaten kayıtlı.")
        return redirect("/inventory/parts/")
    if not name:
        messages.error(request, "Parça adı zorunlu.")
        return redirect("/inventory/parts/")

    p = Part.objects.create(
        branch=branch,
        name=name,
        sku=sku,
        barcode=barcode,
        brand=brand,
        unit=unit,
        sale_price=sale_price,
        cost_price=cost_price,
        min_stock=min_stock,
    )
    # barcode otomatik üretim (modelde varsa)
    try:
        p.ensure_barcode()
    except Exception:
        pass

    record(request,"Stok kartı oluşturuldu",p.pk)
    messages.success(request, "Parça kaydedildi ✅")
    return redirect("/inventory/parts/")


@admin_required
@transaction.atomic
def part_edit(request, pk:int):
    branch = _get_branch(request)
    if not branch:
        messages.error(request, "Aktif şube seçili değil.")
        return redirect("/inventory/parts/")

    p = get_object_or_404(Part.objects.select_for_update(), pk=pk, branch=branch)

    if request.method != "POST":
        return redirect("/inventory/parts/")

    p.name = (request.POST.get("name") or p.name).strip()
    p.sku = (request.POST.get("sku") or p.sku).strip()
    p.barcode = (request.POST.get("barcode") or p.barcode).strip()
    p.brand = (request.POST.get("brand") or p.brand).strip()
    p.unit = (request.POST.get("unit") or p.unit).strip()

    try:
        p.sale_price=number(request.POST.get("sale_price") or p.sale_price,label="Satış")
        p.cost_price=number(request.POST.get("cost_price") or p.cost_price,label="Maliyet")
        p.min_stock=number(request.POST.get("min_stock") or p.min_stock,label="Minimum stok")
    except ValidationError as e:
        messages.error(request," ".join(e.messages))
        return redirect("/inventory/parts/")
    if p.sku and Part.objects.filter(branch=branch,sku=p.sku).exclude(pk=p.pk).exists():
        messages.error(request,"Bu ürün kodu zaten kayıtlı.")
        return redirect("/inventory/parts/")
    p.save()
    record(request,"Stok kartı güncellendi",p.pk)
    messages.success(request, "Parça güncellendi ✅")
    return redirect("/inventory/parts/")


@admin_required
@transaction.atomic
def part_stock_in(request, pk:int):
    branch = _get_branch(request)
    if not branch:
        messages.error(request, "Aktif şube seçili değil.")
        return redirect("/inventory/parts/")

    p = get_object_or_404(Part.objects.select_for_update(), pk=pk, branch=branch)

    if request.method != "POST":
        return redirect("/inventory/parts/")

    try:
        qty=number(request.POST.get("qty"),label="Stok adedi",positive=True)
        unit_cost=number(request.POST.get("unit_cost") or p.cost_price,label="Maliyet")
    except ValidationError as e:
        messages.error(request," ".join(e.messages))
        return redirect("/inventory/parts/")
    note=(request.POST.get("note") or "").strip()[:200]

    StockMove.objects.create(
        branch=branch,
        part=p,
        move_type=StockMove.TYPE_IN,
        qty=qty,
        unit_cost=unit_cost,
        note=note or "Stok girişi",
    )

    record(request,"Stok girişi",p.pk)
    messages.success(request, "Stok girişi yapıldı ✅")
    return redirect("/inventory/parts/")
    
@admin_required
def add_part_to_workorder(request,order_id):
    if request.method!="POST":
        return redirect("/workorders/")
    try:
        with transaction.atomic():
            order=get_object_or_404(WorkOrder.objects.select_for_update(),pk=order_id,branch_id=request.session["active_branch_id"])
            if order.status not in workorder_services.EDITABLE+(WorkOrder.STATUS_WAITING_ADMIN,):
                raise ValidationError("Teslim edilen iş değiştirilemez.")
            workorder_services.add(order,request.POST,worker=False)
        messages.success(request,"Parça kaydedildi ve stok güncellendi.")
    except ValidationError as e:
        messages.error(request," ".join(e.messages))
    return redirect("/workorders/")

@require_GET
@admin_required
def api_parts_search(request):
    """
    Select2: /inventory/api/parts/search/?q=filtre
    JSON: {results:[{id,text,barcode,price,stock},...]}
    """
    branch_id = request.session.get("active_branch_id")
    q = (request.GET.get("q") or "").strip()

    if not branch_id:
        return JsonResponse({"results": []})

    qs = Part.objects.filter(branch_id=branch_id, is_active=True)

    if q:
        qs = qs.filter(
            models.Q(name__icontains=q) |
            models.Q(barcode__icontains=q) |
            models.Q(sku__icontains=q)
        )

    qs = qs.order_by("name")[:30]

    results = []
    for p in qs:
        results.append({
            "id": p.id,
            "text": f"{p.name} ({p.brand})" if p.brand else p.name,
            "barcode": p.barcode,
            "price": str(p.sale_price),
            "stock": str(get_stock(branch_id, p.id)),
        })

    return JsonResponse({"results": results})


@require_GET
@admin_required
def api_part_detail(request, pk: int):
    """
    /inventory/api/parts/<id>/
    """
    branch_id = request.session.get("active_branch_id")
    if not branch_id:
        return JsonResponse({"ok": False}, status=400)

    p = Part.objects.filter(id=pk, branch_id=branch_id, is_active=True).first()
    if not p:
        return JsonResponse({"ok": False}, status=404)

    return JsonResponse({
        "ok": True,
        "id": p.id,
        "name": p.name,
        "barcode": p.barcode,
        "sale_price": str(p.sale_price),
        "stock": str(get_stock(branch_id, p.id)),
    })