from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from .models import Part, StockMove, WorkOrderPart
from .services import get_stock
from apps.workorders.models import WorkOrder
from apps.core.validation import number

EDITABLE = (WorkOrder.STATUS_WAITING, WorkOrder.STATUS_IN_PROGRESS)

def recalc(order):
    lines = list(order.parts.all())
    if lines:
        order.parts_total = sum((p.line_total for p in lines), Decimal("0"))
    order.grand_total = order.labor_total + order.parts_total
    number(order.grand_total, label="Genel toplam")
    order.save(update_fields=["parts_total", "grand_total", "updated_at"])

def add(order, post, *, worker=True):
    # Caller locks order, part row serializes simultaneous stock changes.
    qty = number(post.get("qty", "1"), label="Adet", positive=True)
    part_id = post.get("part_id")
    name = (post.get("part_name") or "").strip()
    if part_id:
        try:
            part = Part.objects.select_for_update().get(pk=int(part_id), branch=order.branch, is_active=True)
        except (Part.DoesNotExist, ValueError):
            raise ValidationError("Parça bulunamadı.")
    elif name and len(name) <= 160:
        part = Part.objects.select_for_update().filter(branch=order.branch, name__iexact=name, is_active=True).first()
        if not part:
            part = Part.objects.create(branch=order.branch, name=name, sku=f"OT-{uuid4().hex[:16]}")
            part.ensure_barcode()
    else:
        raise ValidationError("Stoktan parça seçin veya yeni parça adı girin.")
    stock = get_stock(order.branch_id, part.pk)
    shortage = max(Decimal("0"), qty - max(stock, Decimal("0")))
    if shortage and post.get("external") != "1":
        raise ValidationError(f"Stok yetersiz ({stock}). Dışarıdan temin edildi ise bunu işaretleyin.")
    if shortage:
        StockMove.objects.create(branch=order.branch, part=part, move_type=StockMove.TYPE_IN, qty=shortage,
                                 unit_cost=part.cost_price, workorder=order, note=f"İş #{order.pk}: dışarıdan temin")
    unit = Decimal("0") if worker else number(post.get("unit_price", str(part.sale_price)), label="Birim satış")
    line = WorkOrderPart.objects.create(order=order, part=part, qty=qty, unit_price=unit,
        line_total=number((qty*unit).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),label="Satır tutarı"), unit_cost_snapshot=part.cost_price, external_qty=shortage)
    StockMove.objects.create(branch=order.branch, part=part, move_type=StockMove.TYPE_OUT,
        qty=qty, unit_cost=part.cost_price, note=f"İş #{order.pk} / parça satırı {line.pk}", workorder=order)
    recalc(order)
    return line

def remove(order, line_id):
    try:
        line = WorkOrderPart.objects.select_related("part").get(pk=int(line_id), order=order)
    except (WorkOrderPart.DoesNotExist, ValueError, TypeError):
        raise ValidationError("Parça satırı bulunamadı.")
    part = Part.objects.select_for_update().get(pk=line.part_id)
    cost = line.unit_cost_snapshot if line.unit_cost_snapshot is not None else part.cost_price
    # Restore original consumption. External intake is reversed too (no fictitious inventory).
    StockMove.objects.create(branch=order.branch, part=part, move_type=StockMove.TYPE_IN, qty=line.qty,
        unit_cost=cost, workorder=order, note=f"İş #{order.pk}: parça iptali")
    if line.external_qty:
        StockMove.objects.create(branch=order.branch, part=part, move_type=StockMove.TYPE_OUT, qty=line.external_qty,
            unit_cost=cost, workorder=order, note=f"İş #{order.pk}: dış temin iptali")
    line.delete()
    if not order.parts.exists():
        order.parts_total = Decimal("0")
    recalc(order)

def price_lines(order, post):
    for line in order.parts.select_related("part"):
        sale_key, cost_key = f"sale_{line.pk}", f"cost_{line.pk}"
        if sale_key in post:
            line.unit_price = number(post[sale_key], label="Parça satış")
        if cost_key in post:
            line.unit_cost_snapshot = number(post[cost_key], label="Parça maliyet")
        line.line_total = number((line.qty * line.unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), label="Satır tutarı")
        line.save(update_fields=["unit_price","unit_cost_snapshot","line_total"])
