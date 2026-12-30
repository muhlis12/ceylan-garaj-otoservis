from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from django.contrib.staticfiles import finders
from django.conf import settings
from django.utils import timezone
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, Table, TableStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
import qrcode

def make_pdf(o):
    font="Helvetica"
    paths=[getattr(settings,"RECEIPT_FONT_PATH",""),"/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf","/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf","C:/Windows/Fonts/arial.ttf"]
    for path in paths:
        if path and Path(path).is_file():
            pdfmetrics.registerFont(TTFont("GarajFont",path))
            font="GarajFont"
            break
    buf=BytesIO()
    doc=SimpleDocTemplate(buf,pagesize=A5,leftMargin=10*mm,rightMargin=10*mm,topMargin=8*mm,bottomMargin=8*mm)
    styles=getSampleStyleSheet()
    normal=styles["BodyText"];normal.fontName=font;normal.fontSize=10;normal.leading=14
    title=styles["Title"];title.fontName=font;title.fontSize=18
    story=[]
    logo=finders.find("img/ceylan-garaj-logo.png")
    if o.branch.receipt_logo:
        with o.branch.receipt_logo.open("rb") as f:
            logo=BytesIO(f.read())
    if logo:
        w,h=ImageReader(logo).getSize()
        factor=min(48*mm/w,25*mm/h)
        story.append(Image(logo,width=w*factor,height=h*factor))
    story.extend([Paragraph(escape(o.branch.receipt_name),title),Paragraph(escape(o.branch.receipt_services),normal),Spacer(1,8)])
    rows=[]
    for k,v in [("Fiş No",o.pk),("Tarih",timezone.localtime(o.finished_at).strftime("%d.%m.%Y %H:%M") if o.finished_at else "-"),("Plaka",o.plate_display),("Tür",o.get_kind_display()),("Durum",o.get_status_display()),("Müşteri",o.customer.full_name if o.customer else "-"),("Telefon",o.customer.phone if o.customer else "-"),("Konu",o.subject),("Usta notu",o.worker_note),("Garanti",o.warranty_note)]:
        if v:
            rows.append([Paragraph(escape(str(k)),normal),Paragraph(escape(str(v)).replace("\n","<br/>"),normal)])
    for line in o.parts.select_related("part"):
        rows.append([Paragraph("Parça",normal),Paragraph(escape(f"{line.part.name} × {line.qty} — {line.line_total} TL"),normal)])
    for k,v in [("İşçilik",o.labor_total),("Parça",o.parts_total),("TOPLAM",o.grand_total)]:
        rows.append([Paragraph(k,normal),Paragraph(f"{v} TL",normal)])
    t=Table(rows,colWidths=[32*mm,94*mm]);t.setStyle(TableStyle([("VALIGN",(0,0),(-1,-1),"TOP"),("LINEBELOW",(0,-1),(-1,-1),1,colors.black)]))
    story.extend([t,Spacer(1,8)])
    q=BytesIO();qr=qrcode.QRCode(border=4,box_size=6);qr.add_data(o.branch.instagram_url or settings.INSTAGRAM_URL);qr.make(fit=True);qr.make_image().save(q,format="PNG");q.seek(0)
    story.extend([Image(q,width=30*mm,height=30*mm),Paragraph(escape("@"+(o.branch.instagram_url or settings.INSTAGRAM_URL).strip("/").split("/")[-1]+" • TEŞEKKÜR EDERİZ"),normal)])
    doc.build(story)
    return buf.getvalue()
