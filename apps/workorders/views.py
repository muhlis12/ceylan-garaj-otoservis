import base64
import io
import datetime
from decimal import Decimal
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.contrib.staticfiles import finders
from django.utils.html import escape
from django.utils.dateparse import parse_date
from apps.core.permissions import admin_required, worker_required, resolve_access
from apps.core.validation import number
from apps.core.audit import record
from apps.core.models import BranchMembership
from apps.customers.models import Customer, Vehicle
from apps.inventory.models import Part
from apps.inventory import workorder_services as stock
from apps.notifications.triggers import on_workorder_done, on_workorder_created
from .models import WorkOrder, CashMovement
import qrcode

SERVICES_CATALOG = ["İç-Dış Yıkama", "İç Yıkama", "Dış Yıkama", "Oto Kuaför", "Genel Temizlik",
                    "Motor Yıkama", "Alt Yıkama", "Cilalı Yıkama", "Yağ Bakımı", "Balata Değişimi",
                    "Ön Takım Bakımı", "Şanzıman Bakımı ve Tamiri", "Motor Genel Tamiri",
                    "Elektrik / Elektronik", "Klima Bakımı", "Lastik Değişimi", "Lastik Tamiri", "Lastik Balansı"]

def orders(request):
    return WorkOrder.objects.filter(branch_id=request.session["active_branch_id"])

def get_order(request, pk, lock=False):
    qs = orders(request)
    if lock:
        qs = qs.select_for_update()
    return get_object_or_404(qs, pk=pk)

def normalized_plate(raw):
    return "".join(raw.upper().split())

def repeat_visit_info(order, days=30):
    plate = order.plate_display
    if not plate or plate == "-":
        return None
    hit = (WorkOrder.objects.filter(branch_id=order.branch_id, status=WorkOrder.STATUS_DONE,
           created_at__gte=timezone.now()-datetime.timedelta(days=days), created_at__lt=order.created_at)
           .filter(Q(plate_text__iexact=plate)|Q(vehicle__plate__iexact=plate)).exclude(pk=order.pk)
           .order_by("-created_at").first())
    if hit:
        return {"last_id": hit.pk, "last_date": hit.created_at,
                "delta_days": (timezone.localdate()-timezone.localtime(hit.created_at).date()).days}

def decorate(items):
    for o in items:
        o.is_repeat = bool(repeat_visit_info(o))
    return items

def notify_safely(callback, order):
    try:
        callback(order)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Bildirim gönderilemedi: iş emri %s", order.pk)

def post_note(post, key, default="", max_length=None):
    val = (post.get(key, default) or "").strip()
    if max_length and len(val) > max_length:
        raise ValidationError(f"Alan çok uzun: {key}")
    return val

def km_value(post, default=None):
    if "km" not in post:
        return default
    raw=(post.get("km") or "").strip()
    if not raw:
        return None
    if not raw.isdigit() or len(raw)>9:
        raise ValidationError("Geçerli kilometre girin.")
    return int(raw)

def update_prices(o, post):
    o.labor_total = number(post.get("labor_total", o.labor_total),label="İşçilik")
    if o.parts.exists():
        stock.price_lines(o,post)
        o.parts_total = sum((x.line_total for x in o.parts.all()),Decimal("0"))
    else:
        o.parts_total = number(post.get("parts_total", o.parts_total),label="Parça")
    o.grand_total = number(o.labor_total+o.parts_total,label="Genel toplam")

@admin_required
def workorders_new(request):
    return workorders_list(request)

@admin_required
def workorders_list(request):
    items=decorate(list(orders(request).select_related("customer","vehicle").prefetch_related("parts__part").order_by("-created_at")))
    return render(request,"workorders/workorders_list.html",{"items":items,"prefill_plate":request.GET.get("plate","")[:15],"open_create":request.path.endswith("/new/")})

@admin_required
@require_POST
def workorder_create(request):
    try:
        with transaction.atomic():
            branch,_ = resolve_access(request)
            plate=normalized_plate(request.POST.get("plate_text",""))
            if not plate or len(plate)>15:
                raise ValidationError("Geçerli plaka girin.")
            kind=request.POST.get("kind",WorkOrder.KIND_CAR_WASH)
            if kind not in dict(WorkOrder.KIND_CHOICES):
                raise ValidationError("Geçersiz hizmet türü.")
            km=km_value(request.POST)
            subject=post_note(request.POST,"subject",max_length=120)
            if not subject:
                subject=" / ".join(request.POST.getlist("services"))[:120]
            labor=number(request.POST.get("labor_total","0"),label="İşçilik")
            parts=number(request.POST.get("parts_total","0"),label="Parça")
            total=number(labor+parts)
            v=Vehicle.objects.select_related("customer").filter(branch=branch,plate__iexact=plate).first()
            if not v:
                name=post_note(request.POST,"full_name",max_length=120)
                if not name:
                    raise ValidationError("Yeni plaka için müşteri adı zorunlu.")
                c=Customer.objects.create(branch=branch,full_name=name,phone=post_note(request.POST,"phone",max_length=40),email=post_note(request.POST,"email",max_length=254))
                v=Vehicle.objects.create(branch=branch,customer=c,plate=plate,brand=post_note(request.POST,"vehicle_brand",max_length=60),model=post_note(request.POST,"vehicle_model",max_length=60))
            worker=(BranchMembership.objects.filter(branch=branch,is_active=True,user__is_active=True,role__in=("TECH","WASH")).order_by("id").first())
            o=WorkOrder.objects.create(branch=branch,kind=kind,customer=v.customer,vehicle=v,plate_text=plate,
                 complaint=post_note(request.POST,"complaint"),km=km,subject=subject,labor_total=labor,parts_total=parts,
                 grand_total=total,assigned_to=worker.user if worker else None)
            record(request,"İş emri oluşturuldu",o.pk)
            transaction.on_commit(lambda:notify_safely(on_workorder_created,o))
        messages.success(request,f"İş emri #{o.pk} oluşturuldu.")
    except ValidationError as e:
        messages.error(request," ".join(e.messages))
    return redirect("workorders_list")

@admin_required
@require_POST
def workorder_edit(request, pk):
    try:
        with transaction.atomic():
            o=get_order(request,pk,True)
            if o.status==WorkOrder.STATUS_DONE:
                raise ValidationError("Teslim edilen iş emri değiştirilemez.")
            if request.POST.get("action")=="return":
                if o.status!=WorkOrder.STATUS_WAITING_ADMIN:
                    raise ValidationError("İş admin onayında değil.")
                o.status=WorkOrder.STATUS_IN_PROGRESS
                o.worker_finished_at=None
                o.save(update_fields=["status","worker_finished_at","updated_at"])
            else:
                o.subject=post_note(request.POST,"subject",o.subject,120)
                o.km=km_value(request.POST,o.km)
                o.complaint=post_note(request.POST,"complaint",o.complaint)
                o.staff_note=post_note(request.POST,"staff_note",o.staff_note)
                o.warranty_note=post_note(request.POST,"warranty_note",o.warranty_note)
                if "followup_date" in request.POST:
                    date=request.POST.get("followup_date","")
                    o.followup_date=parse_date(date) if date else None
                    if date and not o.followup_date:
                        raise ValidationError("Geçersiz bakım tarihi.")
                update_prices(o,request.POST)
                o.save()
            record(request,"Ustaya geri gönderildi" if request.POST.get("action")=="return" else "İş emri güncellendi",o.pk)
        messages.success(request,"İş emri güncellendi.")
    except (ValidationError, ValueError) as e:
        messages.error(request," ".join(e.messages) if isinstance(e,ValidationError) else str(e))
    return redirect("workorders_list")

@admin_required
@require_POST
def workorder_done(request,pk):
    try:
        with transaction.atomic():
            o=get_order(request,pk,True)
            if o.is_paid:
                raise ValidationError("Bu iş için ödeme zaten alınmış.")
            if o.status not in (WorkOrder.STATUS_WAITING_ADMIN,WorkOrder.STATUS_DONE):
                raise ValidationError("Önce usta işi tamamlayıp onaya göndermeli.")
            if o.status==WorkOrder.STATUS_DONE and CashMovement.objects.filter(workorder=o).exists():
                raise ValidationError("Bu iş için kasa kaydı zaten var.")
            method=request.POST.get("payment_method","")
            if method not in dict(CashMovement.METHODS):
                raise ValidationError("Ödeme yöntemi seçin.")
            if request.POST.get("confirm_payment")!="1":
                raise ValidationError("Ödemenin alındığını onaylayın.")
            was_done=o.status==WorkOrder.STATUS_DONE
            if not was_done:
                update_prices(o,request.POST)
            if "expected_total" in request.POST and number(request.POST["expected_total"]) != o.grand_total:
                raise ValidationError("Tutar değişti. Sayfayı yenileyip tekrar onaylayın.")
            CashMovement.objects.create(branch=o.branch,workorder=o,direction=CashMovement.INCOME,method=method,
                                        amount=o.grand_total,description=f"İş emri #{o.pk} tahsilatı",created_by=request.user)
            o.payment_method=method
            o.is_paid=True
            o.status=WorkOrder.STATUS_DONE
            o.finished_at=o.finished_at or timezone.now()
            o.save()
            record(request,"Tahsilat kaydedildi",o.pk)
            if not was_done:
                transaction.on_commit(lambda:notify_safely(on_workorder_done,o))
        messages.success(request,"Ödeme alındı, kasa hareketi ve teslim kaydı oluşturuldu.")
        return redirect("workorder_final_print",pk=o.pk)
    except ValidationError as e:
        messages.error(request," ".join(e.messages))
    return redirect("workorders_list")

@worker_required
def my_workorders(request):
    items=decorate(list(orders(request).filter(status__in=stock.EDITABLE).select_related("customer","vehicle").order_by("-created_at")))
    return render(request,"workorders/my_workorders.html",{"items":items})

@worker_required
def worker_workorder_detail(request,pk):
    if request.method=="POST":
        try:
            with transaction.atomic():
                o=get_order(request,pk,True)
                if o.status not in stock.EDITABLE:
                    raise ValidationError("İş admin onayında veya teslim edilmiş; değiştirilemez.")
                action=request.POST.get("action")
                if action in ("save_note","finish"):
                    o.worker_services="|".join(s for s in request.POST.getlist("services") if s in SERVICES_CATALOG)
                    o.worker_note=post_note(request.POST,"worker_note")
                    o.worker_finished_by_name=post_note(request.POST,"finisher_name",max_length=120)
                    if action=="finish":
                        if not o.worker_finished_by_name:
                            raise ValidationError("Kalfa / işlemi yapan kişi adı zorunlu.")
                        if not (o.worker_services or o.worker_note or o.parts.exists()):
                            raise ValidationError("Yapılan işlemi belirtin.")
                        o.worker_finished_at=timezone.now()
                        o.started_at=o.started_at or timezone.now()
                        o.status=WorkOrder.STATUS_WAITING_ADMIN
                    o.save()
                elif action=="start":
                    o.status=WorkOrder.STATUS_IN_PROGRESS
                    o.started_at=o.started_at or timezone.now()
                    o.save()
                elif action=="add_part":
                    stock.add(o,request.POST)
                elif action=="remove_part":
                    stock.remove(o,request.POST.get("line_id"))
                else:
                    raise ValidationError("Geçersiz işlem.")
                record(request,{"start":"İş başlatıldı","save_note":"Usta notu kaydedildi","finish":"Admin onayına gönderildi","add_part":"Parça eklendi","remove_part":"Parça kaldırıldı"}[action],o.pk)
            messages.success(request,"İş admin onayına gönderildi." if action=="finish" else "Kaydedildi.")
            if action=="finish":
                return redirect("my_workorders")
        except ValidationError as e:
            messages.error(request," ".join(e.messages))
        return redirect("worker_detail",pk=pk)
    o=get_order(request,pk)
    if o.status not in stock.EDITABLE:
        return redirect("my_workorders")
    parts=Part.objects.filter(branch=o.branch,is_active=True).order_by("name")
    return render(request,"workorders/worker_detail.html",{"o":o,"repeat_info":repeat_visit_info(o),
                  "services_catalog":SERVICES_CATALOG,"selected_services":o.worker_services.split("|"),"stock_parts":parts})

@worker_required
def worker_parts_search(request,pk):
    from django.http import JsonResponse
    from apps.inventory.services import get_stock
    o=get_order(request,pk)
    if o.status not in stock.EDITABLE:
        return HttpResponseForbidden()
    q=request.GET.get("q","").strip()
    parts=Part.objects.filter(branch=o.branch,is_active=True)
    if q:
        parts=parts.filter(Q(name__icontains=q)|Q(sku__icontains=q)|Q(barcode__icontains=q))
    return JsonResponse({"results":[{"id":p.pk,"text":f"{p.name} • Stok: {get_stock(o.branch_id,p.pk)} {p.unit}"} for p in parts.order_by("name")[:30]]})

@admin_required
def workorder_print(request,pk):
    return render(request,"workorders/print_receipt.html",{"o":get_order(request,pk)})

@admin_required
def workorder_accept_print(request,pk):
    return render(request,"workorders/accept_receipt.html",{"o":get_order(request,pk)})

def _qr_data_uri(text):
    qr=qrcode.QRCode(border=4,box_size=6)
    qr.add_data(text)
    qr.make(fit=True)
    buf=io.BytesIO()
    qr.make_image(fill_color="black",back_color="white").save(buf,format="PNG")
    return "data:image/png;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")

@admin_required
def workorder_final_print(request,pk):
    o=get_order(request,pk)
    if o.status!=WorkOrder.STATUS_DONE:
        return HttpResponseForbidden("Teslim fişi için önce iş emri tamamlanmalı.")
    width=request.GET.get("width","80")
    if width not in ("58","80","A5"):
        width="80"
    return render(request,"workorders/final_receipt.html",{"o":o,"qr_uri":_qr_data_uri(o.branch.instagram_url or settings.INSTAGRAM_URL),"paper":width,"instagram_label":"@"+(o.branch.instagram_url or settings.INSTAGRAM_URL).strip("/").split("/")[-1]})

@admin_required
def workorder_invoice_pdf(request,pk):
    from .receipts import make_pdf
    o=get_order(request,pk)
    if o.status!=WorkOrder.STATUS_DONE:
        return HttpResponseForbidden("Teslim tamamlanmadı.")
    response=HttpResponse(make_pdf(o),content_type="application/pdf")
    response["Content-Disposition"]=f'inline; filename="teslim_{o.pk}.pdf"'
    return response

@admin_required
def cash_list(request):
    from django.db.models import Sum
    today=timezone.localdate()
    date=request.GET.get("date",today.isoformat())
    try:
        day=parse_date(date) or today
    except ValueError:
        day=today
    qs=CashMovement.objects.filter(branch_id=request.session["active_branch_id"],created_at__date=day)
    inc=qs.filter(direction="IN").aggregate(v=Sum("amount"))["v"] or Decimal("0")
    exp=qs.filter(direction="OUT").aggregate(v=Sum("amount"))["v"] or Decimal("0")
    return render(request,"workorders/cash_list.html",{"items":qs,"day":day,"income":inc,"expense":exp,"net":inc-exp})

@admin_required
@require_POST
@transaction.atomic
def cash_create(request):
    try:
        direction=request.POST.get("direction")
        method=request.POST.get("method")
        if direction not in ("IN","OUT") or method not in dict(CashMovement.METHODS):
            raise ValidationError("Geçersiz hareket türü veya ödeme yöntemi.")
        note=post_note(request.POST,"description",max_length=200)
        if not note:
            raise ValidationError("Açıklama zorunlu.")
        movement=CashMovement.objects.create(branch_id=request.session["active_branch_id"],direction=direction,method=method,
            amount=number(request.POST.get("amount"),positive=True),description=note,created_by=request.user)
        record(request,"Kasa hareketi oluşturuldu",movement.pk)
        messages.success(request,"Kasa hareketi eklendi.")
    except ValidationError as e:
        messages.error(request," ".join(e.messages))
    return redirect("cash_list")
