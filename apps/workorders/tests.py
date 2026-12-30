from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from apps.core.models import Branch, BranchMembership
from apps.inventory.models import Part, StockMove, WorkOrderPart
from apps.inventory.services import get_stock
from apps.customers.models import Customer, Vehicle
from apps.tirehotel.models import TireHotelEntry
from .models import WorkOrder, CashMovement

class WorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U=get_user_model()
        cls.a=Branch.objects.create(name="A")
        cls.b=Branch.objects.create(name="B")
        cls.admin=U.objects.create_user(username="admin-test",password="Test12345_")
        cls.worker=U.objects.create_user(username="worker-test",password="Test12345_")
        cls.no_role=U.objects.create_user(username="no-role",password="Test12345_")
        BranchMembership.objects.create(user=cls.admin,branch=cls.a,role="ADMIN")
        BranchMembership.objects.create(user=cls.worker,branch=cls.a,role="TECH")
        cls.order=WorkOrder.objects.create(branch=cls.a,kind="VEHICLE_REPAIR",plate_text="06TEST1")
        cls.other=WorkOrder.objects.create(branch=cls.b,kind="CAR_WASH",plate_text="06OTHER")
        cls.part=Part.objects.create(branch=cls.a,name="Filtre",cost_price=100,sale_price=150)
        StockMove.objects.create(branch=cls.a,part=cls.part,move_type="IN",qty=5)
    def login(self,u):
        self.client.force_login(u)
    def orderpost(self,action,**kw):
        return self.client.post(reverse("worker_detail",args=[self.order.pk]),{"action":action,**kw})
    def test_worker_login_and_no_admin_access(self):
        r=self.client.post("/accounts/login/",{"username":"worker-test","password":"Test12345_"})
        self.assertRedirects(r,"/workorders/my/")
        self.assertEqual(self.client.get("/customers/").status_code,302)
        self.assertEqual(self.client.post("/workorders/create/",{}).status_code,403)
        self.assertEqual(self.client.get(reverse("worker_detail",args=[self.other.pk])).status_code,404)
        self.assertNotContains(self.client.get("/workorders/my/"),"Yeni İş Emri")
    def test_no_role_denied_without_loop(self):
        self.login(self.no_role)
        self.assertRedirects(self.client.get("/customers/"),"/accounts/no-access/",target_status_code=403)
    def test_stale_session_branch_corrected(self):
        self.login(self.worker)
        s=self.client.session;s["active_branch_id"]=self.b.pk;s.save()
        self.assertEqual(self.client.get("/workorders/my/").status_code,200)
        self.assertEqual(self.client.session["active_branch_id"],self.a.pk)
    def test_group_only_does_not_grant_branch(self):
        self.no_role.groups.add(Group.objects.get_or_create(name="USTA")[0])
        self.login(self.no_role)
        self.assertEqual(self.client.get("/workorders/my/").url,"/accounts/no-access/")
    def test_cross_branch_admin_edit_and_fixtures(self):
        self.login(self.admin)
        self.assertEqual(self.client.post(reverse("workorder_edit",args=[self.other.pk]),{"subject":"BAD"}).status_code,404)
        self.assertEqual(self.client.get(reverse("workorder_final_print",args=[self.other.pk])).status_code,404)
        t=TireHotelEntry.objects.create(branch=self.b,rack_code="R1",slot_code="G1")
        self.assertEqual(self.client.post(reverse("tire_checkout",args=[t.pk])).status_code,404)
    def test_admin_create_order(self):
        self.login(self.admin)
        response=self.client.post(reverse("workorder_create"),{"plate_text":"06 ABC 123","full_name":"Test","kind":"VEHICLE_REPAIR","subject":"Yağ"})
        self.assertEqual(response.status_code,302)
        o=WorkOrder.objects.get(plate_text="06ABC123")
        self.assertEqual(o.assigned_to,self.worker)
        self.assertEqual(o.branch,self.a)
    def test_worker_save_finish_price_payment_receipt(self):
        self.login(self.worker)
        self.assertEqual(self.client.get(reverse("worker_detail",args=[self.order.pk])).status_code,200)
        self.orderpost("add_part",part_id=self.part.pk,qty="2")
        self.assertEqual(get_stock(self.a.pk,self.part.pk),3)
        self.orderpost("finish",services=["Yağ Bakımı"],worker_note="Filtre değişti",finisher_name="Kalfa A")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"WAITING_ADMIN")
        self.assertEqual(self.order.worker_services,"Yağ Bakımı")
        self.assertEqual(self.order.worker_note,"Filtre değişti")
        self.assertEqual(self.order.worker_finished_by_name,"Kalfa A")
        self.orderpost("start")
        self.order.refresh_from_db();self.assertEqual(self.order.status,"WAITING_ADMIN")
        self.assertNotContains(self.client.get("/workorders/my/"),"06TEST1")
        self.login(self.admin)
        self.assertContains(self.client.get("/workorders/"),"Kalfa A")
        line=self.order.parts.get()
        self.client.post(reverse("workorder_edit",args=[self.order.pk]),{"labor_total":"200",f"sale_{line.pk}":"150",f"cost_{line.pk}":"100","warranty_note":"3 ay"})
        self.order.refresh_from_db();self.assertEqual(self.order.grand_total,500)
        self.client.post(reverse("workorder_done",args=[self.order.pk]),{"payment_method":"KART","confirm_payment":"1","expected_total":"500"})
        self.order.refresh_from_db()
        self.assertTrue(self.order.is_paid);self.assertEqual(self.order.status,"DONE")
        self.assertEqual(CashMovement.objects.get(workorder=self.order).amount,500)
        self.client.post(reverse("workorder_done",args=[self.order.pk]),{"payment_method":"KART","confirm_payment":"1"})
        self.assertEqual(CashMovement.objects.filter(workorder=self.order).count(),1)
        self.assertContains(self.client.get(reverse("workorder_final_print",args=[self.order.pk])),"data:image/png;base64")
        pdf=self.client.get(reverse("workorder_invoice_pdf",args=[self.order.pk]))
        self.assertEqual(pdf.status_code,200);self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertContains(self.client.get(reverse("cash_list")),"500")
        self.client.logout()
        self.assertEqual(self.client.get(reverse("workorder_final_print",args=[self.order.pk])).status_code,302)
    def test_worker_part_remove_and_external(self):
        self.login(self.worker)
        self.orderpost("add_part",part_id=self.part.pk,qty="2")
        line=self.order.parts.get()
        self.orderpost("remove_part",line_id=line.pk)
        self.assertEqual(get_stock(self.a.pk,self.part.pk),5)
        self.orderpost("add_part",part_name="Yeni dış parça",qty="2",external="1")
        line=self.order.parts.get()
        p=line.part
        self.assertEqual(get_stock(self.a.pk,p.pk),0)
        self.orderpost("remove_part",line_id=line.pk)
        self.assertEqual(get_stock(self.a.pk,p.pk),0)
    def test_negative_and_excess_stock_rejected(self):
        self.login(self.worker)
        self.orderpost("add_part",part_id=self.part.pk,qty="-2")
        self.orderpost("add_part",part_id=self.part.pk,qty="6")
        self.assertEqual(self.order.parts.count(),0)
        self.assertEqual(get_stock(self.a.pk,self.part.pk),5)
    def test_worker_search_does_not_show_prices_or_other_branch(self):
        Part.objects.create(branch=self.b,name="Başka şube",sale_price=999)
        self.login(self.worker)
        r=self.client.get(reverse("worker_parts_search",args=[self.order.pk]))
        self.assertEqual(r.status_code,200)
        self.assertNotContains(r,"Başka şube")
        self.assertNotContains(r,"150")
        self.assertNotContains(r,"price")
    def test_admin_cannot_bypass_worker_or_payment(self):
        self.login(self.admin)
        self.client.post(reverse("workorder_edit",args=[self.order.pk]),{"status":"DONE","is_paid":"1"})
        self.client.post(reverse("workorder_done",args=[self.order.pk]),{"payment_method":"NAKIT","confirm_payment":"1"})
        self.order.refresh_from_db();self.assertEqual(self.order.status,"WAITING");self.assertFalse(self.order.is_paid)
    def test_order_profit_count_and_historical_cost(self):
        WorkOrder.objects.filter(pk=self.order.pk).update(status="DONE",finished_at=timezone.now(),grand_total=1000)
        WorkOrderPart.objects.create(order=self.order,part=self.part,qty=1,unit_cost_snapshot=100)
        p=Part.objects.create(branch=self.a,name="Diğer",cost_price=200)
        WorkOrderPart.objects.create(order=self.order,part=p,qty=1,unit_cost_snapshot=200)
        Part.objects.filter(pk=self.part.pk).update(cost_price=999)
        self.login(self.admin)
        r=self.client.get("/reports/profit/")
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.context["totals"]["revenue"],1000)
        self.assertEqual(r.context["totals"]["profit"],700)
    def test_multiple_blank_sku(self):
        Part.objects.create(branch=self.a,name="A")
        Part.objects.create(branch=self.a,name="B")
        self.assertEqual(Part.objects.filter(branch=self.a,sku="").count(),3)
    def test_admin_user_creation_membership(self):
        self.login(self.admin)
        r=self.client.post("/users/new/",{"username":"newworker","branch_role":"TECH","password1":"StrongPass_1234","password2":"StrongPass_1234"})
        self.assertEqual(r.status_code,302)
        self.assertTrue(BranchMembership.objects.filter(user__username="newworker",branch=self.a,role="TECH").exists())
    def test_admin_pages_render(self):
        self.login(self.admin)
        for url in ["/","/customers/","/workorders/","/workorders/new/","/inventory/parts/","/tirehotel/","/reports/revenue/","/reports/profit/","/users/","/workorders/cash/","/branding/","/audit/"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code,200)

    def test_audit_events_and_brand(self):
        from apps.core.models import AuditEvent
        self.login(self.worker)
        self.orderpost("start")
        self.assertTrue(AuditEvent.objects.filter(branch=self.a,actor=self.worker,event="İş başlatıldı").exists())
        self.assertEqual(self.client.get("/audit/").status_code,302)
        self.login(self.admin)
        r=self.client.post("/branding/",{"receipt_name":"Garaj Test","receipt_services":"Tamir","instagram_url":"https://www.instagram.com/test/"})
        self.assertEqual(r.status_code,302)
        self.a.refresh_from_db()
        self.assertEqual(self.a.receipt_name,"Garaj Test")
        self.assertContains(self.client.get("/audit/"),"İş başlatıldı")
    def test_payment_amount_mismatch(self):
        self.login(self.admin)
        WorkOrder.objects.filter(pk=self.order.pk).update(status="WAITING_ADMIN",labor_total=100,grand_total=100)
        self.client.post(reverse("workorder_done",args=[self.order.pk]),{"payment_method":"KART","confirm_payment":"1","expected_total":"99"})
        self.order.refresh_from_db()
        self.assertFalse(self.order.is_paid)
        self.assertFalse(CashMovement.objects.filter(workorder=self.order).exists())
