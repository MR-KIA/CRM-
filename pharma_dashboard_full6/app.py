from flask import (
    Flask, render_template, url_for, request, session,
    redirect, flash, send_from_directory
)
from datetime import datetime as dt
from datetime import datetime, date
from datetime import timedelta
from collections import OrderedDict
import pandas as pd
import json, os
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager, login_user, logout_user,
    login_required, current_user, UserMixin
)
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import text as sa_text  # for lightweight migrations / PRAGMA

# ---------------------------------------------------------------------
# App / Config
# ---------------------------------------------------------------------
app = Flask(__name__)
app.secret_key = "dev-secret-change-me"  # CHANGE IN PRODUCTION

app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///pharma.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = "uploads"
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

db = SQLAlchemy(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message_category = "warning"


# ---------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(180), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active_flag = db.Column(db.Boolean, default=True)

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def is_active(self):
        return self.is_active_flag


@login_manager.user_loader
def load_user(user_id: str):
    return User.query.get(int(user_id))


class Employee(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    first_name = db.Column(db.String(80), nullable=False)
    last_name = db.Column(db.String(80), nullable=False)
    department = db.Column(db.String(120), nullable=False)

    salary = db.Column(db.Float, nullable=True)
    age = db.Column(db.Integer, nullable=True)
    address = db.Column(db.String(255), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Product(db.Model):
    """
    Master product definition
    """
    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(160), nullable=False)     # product name
    sku = db.Column(db.String(80), unique=True, nullable=False)
    category = db.Column(db.String(120), nullable=True)  # e.g. antibiotic / OTC
    unit = db.Column(db.String(50), nullable=True)       # vial / box / bottle

    # ---- NEW fields to match table columns ----
    generic_name = db.Column(db.String(160), nullable=True)
    dose         = db.Column(db.String(80),  nullable=True)
    packaging    = db.Column(db.String(80),  nullable=True)
    product_code = db.Column(db.String(80),  nullable=True)
    barcode      = db.Column(db.String(120), nullable=True)
    batch_no     = db.Column(db.String(80),  nullable=True)
    mfg_date     = db.Column(db.Date,       nullable=True)  # stored as first day of month
    expiry_date  = db.Column(db.Date,       nullable=True)

    # prices / stock settings
    cost_price = db.Column(db.Float, nullable=True)      # purchase price
    sell_price = db.Column(db.Float, nullable=True)      # sale price
    min_stock = db.Column(db.Integer, nullable=True)     # alert threshold
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class StockLevel(db.Model):
    """
    Current stock per product/location/batch/expiry
    """
    id = db.Column(db.Integer, primary_key=True)

    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)

    location = db.Column(db.String(120), nullable=False)  # "Main WH", "Cold", etc
    quantity = db.Column(db.Integer, nullable=False, default=0)

    batch = db.Column(db.String(80), nullable=True)
    expiry_date = db.Column(db.Date, nullable=True)

    is_active = db.Column(db.Boolean, default=True)

    # mark this lot as "fulfilled / shipped / handled"
    fulfilled = db.Column(db.Boolean, default=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    product = db.relationship("Product", backref="stock_levels")


class Pharmacy(db.Model):
    """
    مشتری مقصد (داروخانه / کلینیک)
    """
    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(160), nullable=False)
    address = db.Column(db.String(255), nullable=True)

    city = db.Column(db.String(120), nullable=True)
    lat = db.Column(db.Float, nullable=True)
    lng = db.Column(db.Float, nullable=True)

    is_active = db.Column(db.Boolean, default=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class DispatchOrder(db.Model):
    """
    سفارش توزیع برای یک داروخانه مشخص در یک روز.
    """
    id = db.Column(db.Integer, primary_key=True)

    pharmacy_id = db.Column(db.Integer, db.ForeignKey("pharmacy.id"), nullable=False)

    picker_name = db.Column(db.String(120), nullable=True)  # داخل انبار
    driver_name = db.Column(db.String(120), nullable=True)  # راننده

    priority = db.Column(db.String(20), default="Medium")
    # High / Medium / Low

    status = db.Column(db.String(20), default="Queued")
    # Queued / Picking / Packed / EnRoute / Delivered / Issue

    scheduled_date = db.Column(db.Date, nullable=True)
    delivered_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    pharmacy = db.relationship("Pharmacy", backref="dispatch_orders")


class DispatchItem(db.Model):
    """
    ردیف‌های داخل یک DispatchOrder: چی باید بره و چند تا.
    """
    id = db.Column(db.Integer, primary_key=True)

    order_id = db.Column(db.Integer, db.ForeignKey("dispatch_order.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)

    qty_requested = db.Column(db.Integer, nullable=False, default=0)
    qty_picked = db.Column(db.Integer, nullable=False, default=0)

    picked = db.Column(db.Boolean, default=False)

    dispatch_order = db.relationship("DispatchOrder", backref="items")
    product = db.relationship("Product")


class StockMovement(db.Model):
    """
    Every stock change, for audit trail.
    inbound / outbound / adjust
    """
    id = db.Column(db.Integer, primary_key=True)

    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    movement_type = db.Column(db.String(20), nullable=False)  # inbound/outbound/adjust
    quantity = db.Column(db.Integer, nullable=False)          # delta (+/-)
    location = db.Column(db.String(120), nullable=False)
    reason = db.Column(db.String(255), nullable=True)

    # outbound-specific info:
    buyer_name = db.Column(db.String(160), nullable=True)
    sale_date = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    product = db.relationship("Product", backref="movements")


# ---------------------------
# Finance models
# ---------------------------

class FactoryExpense(db.Model):
    """
    خرج‌های کلی کارخانه: سوخت، مواد مصرفی، حمل‌ونقل، هرچی.
    """
    id = db.Column(db.Integer, primary_key=True)
    category = db.Column(db.String(120), nullable=False)   # e.g. Fuel, Packaging, Transport
    description = db.Column(db.String(255), nullable=True)
    amount = db.Column(db.Float, nullable=False, default=0.0)
    spent_date = db.Column(db.Date, nullable=False, default=date.today)
    note = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Bill(db.Model):
    """
    قبض‌ها / فاکتورها از بیرون: برق، آب، اجاره، تامین‌کننده و ...
    """
    id = db.Column(db.Integer, primary_key=True)
    vendor = db.Column(db.String(160), nullable=False)      # who we pay
    description = db.Column(db.String(255), nullable=True)
    amount_due = db.Column(db.Float, nullable=False, default=0.0)
    due_date = db.Column(db.Date, nullable=True)
    is_paid = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class MaintenanceRecord(db.Model):
    """
    هزینه‌های نگهداری/مینتیننس دستگاه، ماشین، سردخانه و ...
    """
    id = db.Column(db.Integer, primary_key=True)
    asset_name = db.Column(db.String(160), nullable=False)   # e.g. "Cold Room #2"
    issue_desc = db.Column(db.String(255), nullable=True)
    amount = db.Column(db.Float, nullable=True)
    maintenance_date = db.Column(db.Date, nullable=False, default=date.today)
    status = db.Column(db.String(50), default="Done")        # Done / Pending
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Payroll(db.Model):
    """
    حقوق پرسنل: ماه، نفر، مبلغ
    """
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)

    period_month = db.Column(db.String(7), nullable=False)  # "2025-10"
    gross_amount = db.Column(db.Float, nullable=False, default=0.0)
    net_amount = db.Column(db.Float, nullable=False, default=0.0)

    paid_date = db.Column(db.Date, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    employee = db.relationship("Employee", backref="payroll_rows")


# init DB + seed admin
with app.app_context():
    db.create_all()

    # --- lightweight migration to add new columns if missing (SQLite safe) ---
    def ensure_product_columns():
        cols_needed = {
            "generic_name": "TEXT",
            "dose": "TEXT",
            "packaging": "TEXT",
            "product_code": "TEXT",
            "barcode": "TEXT",
            "batch_no": "TEXT",
            "mfg_date": "DATE",
            "expiry_date": "DATE",
        }
        existing = {row[1] for row in db.session.execute(sa_text("PRAGMA table_info(product)")).fetchall()}
        for col, ctype in cols_needed.items():
            if col not in existing:
                db.session.execute(sa_text(f"ALTER TABLE product ADD COLUMN {col} {ctype}"))
        db.session.commit()

    try:
        ensure_product_columns()
    except Exception as e:
        # Non-fatal in case of permissions/other engines
        print("Migration warning:", e)
    # ------------------------------------------------------------------------

    if not User.query.filter_by(email="admin@example.com").first():
        u = User(email="admin@example.com")
        u.set_password("admin123")  # <-- change this later
        db.session.add(u)
        db.session.commit()


# ---------------------------------------------------------------------
# I18N
# ---------------------------------------------------------------------
I18N = {
    "en": {
        "brand_name": "inVEST Pharma",
        "home": "Home",
        "personnel": "Personnel",
        "contact": "Contact Us",
        "support": "Support",
        "inventory": "Inventory",
        "inventory_instock": "In Stock",
        "inventory_sold": "Sold Items",
        "finance": "Finance",

        "updated": "Updated",
        "total_sales": "Total Sales",
        "total_units": "Total Units",
        "mom": "MoM Growth",
        "yoy": "YoY Growth",
        "sales_trend": "Total Sales Trend",
        "currency": "Currency",
        "usd": "USD",
        "top5": "Top 5 Performing Brands / SKUs",
        "share_of_portfolio": "Share of portfolio by sales",
        "brand": "Brand",
        "sku": "SKU",
        "sales": "Sales",
        "units": "Units",
        "share": "Share",
        "placeholder": "Placeholder content",
        "lang_label": "Language",

        "personnel_heading": "Personnel",
        "add_employee": "Add Employee",
        "first_name": "First Name",
        "last_name": "Last Name",
        "department": "Department",
        "salary_label": "Salary (optional)",
        "age_label": "Age (optional)",
        "address_label": "Address (optional)",
        "save": "Save",
        "upload_excel": "Upload Excel/CSV",
        "download_template": "Download template",
        "employees": "Employees",
        "actions": "Actions",
        "imported_ok": "Records imported successfully.",
        "added_ok": "Record added.",
        "updated_ok": "Record updated.",
        "deleted_ok": "Record deleted.",
        "bad_file": "Unsupported file type.",
        "required_missing": "Required fields are missing on some rows.",

        "inventory_heading": "Inventory",
        "add_item": "Add Item",
        "name": "Name",
        "quantity": "Quantity",
        "location": "Location",
        "batch": "Batch",
        "expiry": "Expiry",
        "price": "Unit Price (optional)",
        "status": "Status",
        "import_tip": "Headers: name, sku, quantity, location, batch, expiry, price, status",
        "items": "Items",

        "internal_dashboard": "internal dashboard",
        "overview_kpis": "Overview & KPIs",
        "help_assistance": "Help & assistance",
        "gross_margin": "Gross / margin",
        "company_site": "Company site",
        "staff_label": "staff",
        "log_out": "Log out",
        "sign_out": "Sign out",
        "last_update": "Last update",

        # dispatch / logistics strings
        "dispatch_console": "Dispatch Console",
        "dispatch_orders": "Orders",
        "dispatch_assign": "Assign",
        "dispatch_reassign": "Reassign",
        "dispatch_picker": "Picker",
        "dispatch_driver": "Driver",
        "priority": "Priority",
        "status": "Status",
        "queued": "Queued",
        "picking": "Picking",
        "packed": "Packed",
        "enroute": "En Route",
        "delivered": "Delivered",
        "issue": "Issue",
        "scheduled": "Scheduled",
        "pharmacy": "Pharmacy",
        "city": "Area",
        "created": "Created",
        "items_count": "Items",
        "picked_count": "Picked",
        "no_orders": "No dispatch orders yet.",

        "route_optimization": "Route Optimization",
        "mode": "Mode",
        "shortest": "Shortest",
        "distance": "Distance",
        "duration": "Duration",
        "cost": "Cost",

        "representative_pickups": "Picker Progress",
        "delivery_records": "Delivery Records",
        "last_7_days": "Last 7 Days",
        "export": "Export",
        "filter": "Filter",

        "dispatch_checklist": "Dispatch Checklist",
        "check_verify_order": "Verify Order Details",
        "check_confirm_inventory": "Confirm Inventory Levels",
        "check_print_labels": "Print Shipping Labels",
        "check_inspect_cold": "Inspect Cold Chain Items",
        "check_signatures": "Obtain Necessary Signatures",

        "confirm_pick_for_order": "Confirm this order is fully picked and reserve stock?",
        "confirm_mark_delivered": "Mark this order as delivered?",

        "total_products": "Total products",
        "products_title": "Products",
        "add_product": "Add Product",
        "name_sku_required": "Name, SKU are required",
        "category_label": "Category",
        "unit_label": "Unit",
        "min_stock": "Min Stock",
        "cost_price_label": "Cost Price",
        "sell_price_label": "Sell Price",
        "active_label": "Active",
        "off_label": "off",
        "buy_label": "Buy",
        "sell_label": "Sell",
        "edit_label": "Edit",

        "reports_title": "Reports",
        "reports_subtitle": "Sales performance and customers in selected range",

        "filter_range": "Filter Range",
        "filter_hint": "Choose start / end date then Apply",
        "start_date": "Start Date",
        "end_date": "End Date",
        "apply": "Apply",
        "showing_range": "Showing",

        "units_sold": "Units Sold",
        "sales_value_usd": "Sales Value (USD)",
        "unique_buyers_label": "Unique Buyers",
        "top_buyer_label": "Top Buyer",
        "highest_spend": "Highest total spend",

        "top_buyers": "Top Buyers",
        "biggest_customers": "Biggest customers by value",
        "buyer": "Buyer",
        "units_col": "Units",
        "est_value": "Est. Value ($)",
        "unknown_buyer": "Unknown",
        "no_sales_period": "No outbound sales in this period.",

        "top_products": "Top Products",
        "fast_movers": "Fast movers by quantity",
        "product_sku_col": "Product / SKU",
        "units_sold_col": "Units Sold",
        "no_movement_period": "No product movement in this period.",

        # finance labels
        "finance_overview": "Finance Overview",
        "factory_expenses": "Factory Expenses",
        "bills": "Bills",
        "maintenance": "Maintenance",
        "payroll": "Payroll",

        "expense_category": "Category",
        "expense_description": "Description",
        "expense_amount": "Amount",
        "expense_date": "Date",
        "expense_note": "Note",

        "bill_vendor": "Vendor",
        "bill_desc": "Description",
        "bill_amount": "Amount Due",
        "bill_due": "Due Date",
        "bill_paid": "Paid?",

        "maint_asset": "Asset / Machine",
        "maint_issue": "Issue / Work",
        "maint_amount": "Cost",
        "maint_date": "Date",
        "maint_status": "Status",

        "payroll_employee": "Employee",
        "payroll_month": "Month (YYYY-MM)",
        "payroll_gross": "Gross",
        "payroll_net": "Net",
        "payroll_paid_date": "Paid Date",

        "add_row": "Add",
        "mark_paid": "Mark Paid",
        "paid": "Paid",
        "pending": "Pending",
    },

    "tr": {
        "brand_name": "inVEST Pharma",
        "home": "Ana Sayfa",
        "personnel": "Personel",
        "contact": "İletişim",
        "support": "Destek",
        "inventory": "Depo",
        "inventory_instock": "Stokta",
        "inventory_sold": "Satılanlar",
        "finance": "Finans",

        "updated": "Güncellendi",
        "total_sales": "Toplam Satış",
        "total_units": "Toplam Adet",
        "mom": "Aydan Aya Büyüme",
        "yoy": "Yıldan Yıla Büyüme",
        "sales_trend": "Toplam Satış Eğilimi",
        "currency": "Para Birimi",
        "usd": "USD",
        "top5": "En Başarılı 5 Marka / SKU",
        "share_of_portfolio": "Satışa göre portföy payı",
        "brand": "Marka",
        "sku": "SKU",
        "sales": "Satış",
        "units": "Adet",
        "share": "Pay",
        "placeholder": "Yer tutucu içerik",
        "lang_label": "Dil",

        "personnel_heading": "Personel",
        "add_employee": "Çalışan Ekle",
        "first_name": "Ad",
        "last_name": "Soyad",
        "department": "Departman",
        "salary_label": "Maaş (opsiyonel)",
        "age_label": "Yaş (opsiyonel)",
        "address_label": "Adres (opsiyonel)",
        "save": "Kaydet",
        "upload_excel": "Excel/CSV Yükle",
        "download_template": "Şablonu indir",
        "employees": "Çalışanlar",
        "actions": "İşlemler",
        "imported_ok": "Kayıtlar içe aktarıldı.",
        "added_ok": "Kayıt eklendi.",
        "updated_ok": "Kayıt güncellendi.",
        "deleted_ok": "Kayıt silindi.",
        "bad_file": "Desteklenmeyen dosya türü.",
        "required_missing": "Bazı satırlarda zorunlu alanlar eksik.",

        "inventory_heading": "Depo",
        "add_item": "Ürün Ekle",
        "name": "Ad",
        "quantity": "Miktar",
        "location": "Konum",
        "batch": "Parti",
        "expiry": "SKT",
        "price": "Birim Fiyat (opsiyonel)",
        "status": "Durum",
        "import_tip": "Başlıklar: name, sku, quantity, location, batch, expiry, price, status",
        "items": "Ürünler",

        "internal_dashboard": "iç sistem panelی",
        "overview_kpis": "Genel Bakış & KPI",
        "help_assistance": "Yardım & destek",
        "gross_margin": "Brüt / marj",
        "company_site": "Şirket sitesi",
        "staff_label": "personel",
        "log_out": "Çıkış",
        "sign_out": "Çıkış yap",
        "last_update": "Son güncelleme",

        "dispatch_console": "Sevkiyat Konsolu",
        "dispatch_orders": "Siparişler",
        "dispatch_assign": "Ata",
        "dispatch_reassign": "Yeniden Ata",
        "dispatch_picker": "Hazırlayan",
        "dispatch_driver": "Kurye",
        "priority": "Öncelik",
        "status": "Durum",
        "queued": "Beklemede",
        "picking": "Toplanıyor",
        "packed": "Hazır",
        "enroute": "Yolda",
        "delivered": "Teslim Edildi",
        "issue": "Sorun",
        "scheduled": "Planlı",
        "pharmacy": "Eczane",
        "city": "Bölge",
        "created": "Oluşturuldu",
        "items_count": "Ürün",
        "picked_count": "Hazırlandı",
        "no_orders": "Henüz sevkiyat siparişi yok.",

        "route_optimization": "Rota Optimizasyonu",
        "mode": "Mod",
        "shortest": "En Kısa",
        "distance": "Mesafe",
        "duration": "Süre",
        "cost": "Maliyet",

        "representative_pickups": "Hazırlama İlerlemesi",
        "delivery_records": "Teslim Kayıtları",
        "last_7_days": "Son 7 Gün",
        "export": "Dışa Aktar",
        "filter": "Filtre",

        "dispatch_checklist": "Kontrol Listesi",
        "check_verify_order": "Sipariş Detaylarını Doğрula",
        "check_confirm_inventory": "Stok Seviyelerini Kontrol Et",
        "check_print_labels": "Kargo Etiketi Yazdır",
        "check_inspect_cold": "Soğuk Zinciri Kontrol Et",
        "check_signatures": "İmzaları Al",

        "confirm_pick_for_order": "Bu sipariş tamamen toplandı و stoktan düşülsün mü?",
        "confirm_mark_delivered": "Sipariş teslim edildi olarak işaretلensin mi?",

        "total_products": "Toplam ürün",
        "products_title": "Ürünler",
        "add_product": "Ürün Ekle",
        "name_sku_required": "İsim ve SKU zorunlu",
        "category_label": "Kategori",
        "unit_label": "Birim",
        "min_stock": "Minimum Stok",
        "cost_price_label": "Alış Fiyatı",
        "sell_price_label": "Satış Fiyatı",
        "active_label": "Aktif",
        "off_label": "kapalı",
        "buy_label": "Alış",
        "sell_label": "Satış",
        "edit_label": "Düzenle",

        "reports_title": "Raporlar",
        "reports_subtitle": "Seçilen tarih aralığında satış performansı ve müşteriler",

        "filter_range": "Tarih Aralığı",
        "filter_hint": "Başlangıç / bitiş seçin sonra Uygula",
        "start_date": "Başlangıç",
        "end_date": "Bitiş",
        "apply": "Uygula",
        "showing_range": "Gösterilen",

        "units_sold": "Satılan Adet",
        "sales_value_usd": "Satış Değeri (USD)",
        "unique_buyers_label": "Benzersiz Alıcı",
        "top_buyer_label": "En Büyük Alıcı",
        "highest_spend": "En yüksek toplam harcama",

        "top_buyers": "En Büyük Alıcılar",
        "biggest_customers": "Değere göre en büyük müşteriler",
        "buyer": "Alıcı",
        "units_col": "Adet",
        "est_value": "Tahmini Değer ($)",
        "unknown_buyer": "Bilinmiyor",
        "no_movement_period": "Bu dönemde ürün حرکتی yok.",

        "top_products": "En Çok Giden Ürünler",
        "fast_movers": "Hızlı dönen ürünler",
        "product_sku_col": "Ürün / SKU",
        "units_sold_col": "Satılan Adet",
        "no_movement_period": "Bu dönemde ürün حرکتی yok.",

        # finance labels (Turkish placeholders / can localize later)
        "finance_overview": "Finans Özeti",
        "factory_expenses": "Fabrika Giderleri",
        "bills": "Faturalar",
        "maintenance": "Bakım / Maintenance",
        "payroll": "Maaş Bordrosu",

        "expense_category": "Kategori",
        "expense_description": "Açıklama",
        "expense_amount": "Tutar",
        "expense_date": "Tarih",
        "expense_note": "Нot",

        "bill_vendor": "Firma",
        "bill_desc": "Açıklama",
        "bill_amount": "Tutar",
        "bill_due": "Son Tarih",
        "bill_paid": "Ödendi mi?",

        "maint_asset": "Ekipman",
        "maint_issue": "Sorun / İş",
        "maint_amount": "Maliyet",
        "maint_date": "Tarih",
        "maint_status": "Durum",

        "payroll_employee": "Çalışan",
        "payroll_month": "Ay (YYYY-MM)",
        "payroll_gross": "Brüt",
        "payroll_net": "Net",
        "payroll_paid_date": "Ödeme Tarihi",

        "add_row": "Ekle",
        "mark_paid": "Ödendi",
        "paid": "Ödendi",
        "pending": "Beklemede",
    },
}

# helper t for Python-side render_template arg (only for places using t=_t)
def _t(key: str):
    lang = session.get("lang", "en")
    return I18N.get(lang, I18N["en"]).get(key, key)


def get_lang():
    lang = request.args.get("lang")
    if lang in I18N:
        session["lang"] = lang
        return lang
    return session.get("lang", "en")


# robust checkbox reader (handles hidden 0 + checkbox 1)
def checkbox_true(name: str) -> bool:
    vals = request.form.getlist(name)
    return any(v in ("1", "on", "true", "True") for v in vals)


def parse_month(val):
    """Parse 'YYYY-MM' from <input type=month>, return date(y, m, 1) or None."""
    if not val:
        return None
    try:
        y, m = map(int, val.split("-"))
        return date(y, m, 1)
    except Exception:
        return None


# NEW: robust date parser for Excel cells (YYYY-MM-DD or YYYY-MM or pandas timestamps)
def parse_date_cell(v):
    """
    پذیرش انواع ورودی اکسل: Timestamp/str/NaN -> date یا None
    - 'YYYY-MM-DD' یا 'YYYY-MM'
    - pandas.Timestamp / datetime / date
    """
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        import pandas as _pd
        if isinstance(v, _pd.Timestamp):
            return v.date()
    except Exception:
        pass
    s = str(v).strip()
    if not s:
        return None
    try:
        return dt.strptime(s, "%Y-%m-%d").date()
    except Exception:
        pass
    try:
        y, m = map(int, s.split("-")[:2])
        return date(y, m, 1)
    except Exception:
        return None


@app.route("/inventory/products/board")
def inventory_products_board():
    lang = get_lang()
    now = datetime.utcnow().date()
    days_threshold = 60  # Expiring soon window

    q = request.args.get("q", "").strip()
    where = []
    if q:
        like = f"%{q}%"
        try:
            where.append(or_(
                Product.name.ilike(like),
                Product.sku.ilike(like),
                Product.generic_name.ilike(like),
                Product.category.ilike(like)
            ))
        except Exception:
            where.append(or_(
                Product.name.ilike(like),
                Product.sku.ilike(like),
                Product.category.ilike(like)
            ))

    totals_subq = (
        db.session.query(
            StockLevel.product_id.label("pid"),
            func.coalesce(func.sum(StockLevel.quantity), 0).label("qty"),
            func.max(StockLevel.created_at).label("last_in_at")
        )
        .group_by(StockLevel.product_id)
        .subquery()
    )

    total_skus = db.session.query(Product.id).filter(Product.is_active == True).count()

    stock_value = (
        db.session.query(
            func.coalesce(func.sum(
                (func.coalesce(Product.sell_price, Product.cost_price, 0)) *
                func.coalesce(totals_subq.c.qty, 0)
            ), 0)
        )
        .outerjoin(totals_subq, totals_subq.c.pid == Product.id)
        .filter(Product.is_active == True)
        .scalar() or 0
    )

    expiring_soon = (
        db.session.query(StockLevel.id)
        .filter(StockLevel.expiry_date.isnot(None))
        .filter(StockLevel.expiry_date <= (now + timedelta(days=days_threshold)))
        .count()
    )

    items = (
        db.session.query(Product, totals_subq.c.qty.label("total_qty"))
        .outerjoin(totals_subq, totals_subq.c.pid == Product.id)
        .filter(*where) if where else
        db.session.query(Product, totals_subq.c.qty.label("total_qty")).outerjoin(totals_subq, totals_subq.c.pid == Product.id)
    ).order_by(Product.name.asc()).limit(200).all()

    pid = request.args.get("pid", type=int)
    selected_product = None
    selected_levels = []
    if pid:
        selected_product = db.session.get(Product, pid)
        selected_levels = (
            db.session.query(StockLevel)
            .filter(StockLevel.product_id == pid)
            .order_by(StockLevel.expiry_date.asc().nulls_last())
            .limit(10)
            .all()
        )

    stock_by_location = (
        db.session.query(StockLevel.location, func.coalesce(func.sum(StockLevel.quantity), 0))
        .group_by(StockLevel.location)
        .order_by(func.coalesce(func.sum(StockLevel.quantity), 0).desc())
        .limit(3)
        .all()
    )
    cold_qty = (
        db.session.query(func.coalesce(func.sum(StockLevel.quantity), 0))
        .filter(StockLevel.location.ilike("%cold%"))
        .scalar() or 0
    )
    total_qty_all = (
        db.session.query(func.coalesce(func.sum(StockLevel.quantity), 0))
        .scalar() or 1
    )
    cold_pct = int(round((cold_qty / total_qty_all) * 100))

    return render_template(
        "inventory_products_board.html",
        now=datetime.utcnow(),
        lang=lang,
        t=_t,
        nav_active="inventory",
        sub_active="products_board",
        total_skus=total_skus,
        stock_value=stock_value,
        expiring_soon=expiring_soon,
        items=items,
        q=q,
        selected_product=selected_product,
        selected_levels=selected_levels,
        stock_by_location=stock_by_location,
        cold_pct=cold_pct
    )


@app.context_processor
def inject_i18n():
    lang = get_lang()

    def t(key):
        return I18N.get(lang, I18N["en"]).get(key, key)

    return {"t": t, "lang": lang, "now": datetime.utcnow()}


# ---------------------------------------------------------------------
# Dashboard helpers
# ---------------------------------------------------------------------
def read_table_any(path, **kwargs):
    """
    Try CSV, XLSX, etc.
    """
    if not path:
        raise ValueError("DATA_XL_PATH is empty")

    lp = path.lower()
    if lp.endswith(".csv"):
        return pd.read_csv(path)

    if lp.endswith(".xlsx") or lp.endswith(".xlsm"):
        return pd.read_excel(path, engine="openpyxl", **kwargs)

    if lp.endswith(".xls"):
        return pd.read_excel(path, engine="xlrd", **kwargs)

    return pd.read_excel(path, engine="openpyxl", **kwargs)


DATA_XL_PATH = os.path.join("data", "sample_data.xlsx")


def load_monthly_sales():
    """
    Return OrderedDict("YYYY-MM" -> {sales, units})
    """
    try:
        df = read_table_any(DATA_XL_PATH, sheet_name="monthly_sales")
    except Exception as e:
        print("read_excel failed -> fallback CSV monthly_sales.csv:", e)
        df = pd.read_csv(os.path.join("data", "monthly_sales.csv"))

    df = df.sort_values("month")
    return OrderedDict(
        (str(r["month"]), {"sales": float(r["sales"]), "units": float(r["units"])})
        for _, r in df.iterrows()
    )


def load_sku_performance():
    try:
        df = read_table_any(DATA_XL_PATH, sheet_name="sku_performance")
    except Exception as e:
        print("read_excel failed -> fallback CSV sku_performance.csv:", e)
        df = pd.read_csv(os.path.join("data", "sku_performance.csv"))

    return [
        {
            "brand": str(r["brand"]),
            "sku": str(r["sku"]),
            "sales": float(r["sales"]),
            "units": float(r["units"]),
        }
        for _, r in df.iterrows()
    ]


def pct_change(cur, prev):
    if prev == 0:
        return 0.0
    return round((cur - prev) / prev * 100.0, 2)


def compute_growth(monthly_sales):
    """
    mom: last month vs month before
    yoy: last month vs same month last year
    """
    months = list(monthly_sales.keys())
    last, prev = months[-1], months[-2]

    mom_val = pct_change(
        monthly_sales[last]["sales"],
        monthly_sales[prev]["sales"]
    )

    last_dt = dt.strptime(last, "%Y-%m")
    key_same_month_last_year = f"{last_dt.year-1}-{last_dt.month:02d}"

    yoy_base = monthly_sales.get(key_same_month_last_year, monthly_sales[months[0]])
    yoy_val = pct_change(
        monthly_sales[last]["sales"],
        yoy_base["sales"]
    )

    return mom_val, yoy_val


def top5_skus(sku_perf):
    """
    rank & %share
    """
    top = sorted(sku_perf, key=lambda x: x["sales"], reverse=True)[:5]
    total_all_sales = sum(s["sales"] for s in sku_perf) or 1.0
    for i, s in enumerate(top, 1):
        s["rank"] = i
        s["share"] = round(s["sales"] / total_all_sales * 100, 2)
    return top, total_all_sales


def get_low_stock_alerts(threshold_override=None):
    """
    Build low-stock alert list for dashboard.
    Only checks active, unfulfilled stock.
    """
    stock_sums = (
        db.session.query(
            StockLevel.product_id,
            func.sum(StockLevel.quantity).label("qty_sum")
        )
        .filter(StockLevel.is_active == True)
        .filter(StockLevel.fulfilled == False)
        .group_by(StockLevel.product_id)
        .all()
    )

    alerts = []
    for product_id, qty_sum in stock_sums:
        prod = Product.query.get(product_id)
        if not prod or not prod.is_active:
            continue

        current_qty = int(qty_sum or 0)

        if threshold_override is not None:
            min_level = int(threshold_override)
        else:
            min_level = int(prod.min_stock) if (prod.min_stock is not None) else None

        if min_level is None:
            continue

        if current_qty < min_level:
            alerts.append({
                "product_name": prod.name,
                "sku": prod.sku,
                "total_qty": current_qty,
                "min_stock": min_level
            })

    alerts.sort(key=lambda a: (a["total_qty"] - a["min_stock"]))
    return alerts


# ======== NEW: Top5 واقعی از خروجی‌های انبار ========
def top5_from_outbound_sales(days_back=None):
    """
    Top 5 SKU بر اساس ارزش فروش واقعی از StockMovement (movement_type='outbound').
    اگر days_back داده شود، فقط بازه اخیر (n روز گذشته) محاسبه می‌شود.
    خروجی: (top_list, total_sales_all)
    top_list: [{brand, sku, sales, units, rank, share}]
    """
    base = (
        db.session.query(
            Product.id.label("pid"),
            Product.name.label("brand"),
            Product.sku.label("sku"),
            func.sum(func.abs(StockMovement.quantity)).label("units"),
            func.sum(
                func.abs(StockMovement.quantity) * func.coalesce(Product.sell_price, 0.0)
            ).label("sales"),
        )
        .join(Product, StockMovement.product_id == Product.id)
        .filter(StockMovement.movement_type == "outbound")
    )

    if days_back:
        since = datetime.utcnow() - timedelta(days=days_back)
        base = base.filter(StockMovement.created_at >= since)

    rows = (
        base.group_by("pid", "brand", "sku")
        .order_by(sa_text("sales DESC"))
        .limit(5)
        .all()
    )

    total_q = (
        db.session.query(
            func.coalesce(
                func.sum(
                    func.abs(StockMovement.quantity) * func.coalesce(Product.sell_price, 0.0)
                ),
                0.0,
            )
        )
        .join(Product, StockMovement.product_id == Product.id)
        .filter(StockMovement.movement_type == "outbound")
    )
    if days_back:
        total_q = total_q.filter(StockMovement.created_at >= since)

    total_sales_all = float(total_q.scalar() or 0.0) or 1.0

    top = []
    for idx, r in enumerate(rows, start=1):
        share = round((float(r.sales or 0.0) / total_sales_all) * 100.0, 2)
        top.append(
            {
                "rank": idx,
                "brand": r.brand,
                "sku": r.sku,
                "sales": float(r.sales or 0.0),
                "units": int(r.units or 0),
                "share": share,
            }
        )
    return top, total_sales_all


# ---------------------------------------------------------------------
# Auth routes
# ---------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        pw = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()

        if user and user.check_password(pw):
            login_user(user, remember=False)
            nxt = request.args.get("next")
            return redirect(nxt or url_for("home"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    # FIXED: must be string "POST"
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Email and password are required.", "danger")
            return redirect(url_for("register"))

        if User.query.filter_by(email=email).first():
            flash("Email already registered.", "warning")
            return redirect(url_for("register"))

        u = User(email=email)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()

        flash("Account created. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


# ---------------------------------------------------------------------
# Home dashboard
# ---------------------------------------------------------------------
@app.route("/")
@login_required
def home():
    # هنوز نمودار را از فایل نمونه می‌گیریم (در صورت نیاز، بعداً واقعی‌اش می‌کنیم)
    ms = load_monthly_sales()
    labels = [pd.to_datetime(m).strftime("%b %y") for m in ms.keys()]
    sales_values = [v["sales"] for v in ms.values()]
    unit_values = [v["units"] for v in ms.values()]

    mom_val, yoy_val = compute_growth(ms)

    # --- Top5 واقعی از خروجی‌های انبار ---
    # برای بازه‌ی خاص مثلاً 90 روز اخیر: days_back=90
    top5_real, _ = top5_from_outbound_sales(days_back=None)

    # اگر هنوز داده نداری، fallback به نمونه‌ها
    if not top5_real:
        sp = load_sku_performance()
        top5_real, _ = top5_skus(sp)

    # low stock alerts
    low_stock_alerts = get_low_stock_alerts()

    return render_template(
        "home.html",
        nav_active="home",
        sub_active=None,

        labels=json.dumps(labels),
        sales_values=json.dumps(sales_values),
        unit_values=json.dumps(unit_values),

        total_sales=sum(sales_values),
        total_units=sum(unit_values),
        mom=mom_val,
        yoy=yoy_val,
        top5=top5_real,

        low_stock_alerts=low_stock_alerts,

        employees=Employee.query.all()
    )


# ---------------------------------------------------------------------
# Personnel (CRUD + import)
# ---------------------------------------------------------------------
@app.route("/personnel", methods=["GET"])
@login_required
def personnel():
    employees = Employee.query.order_by(Employee.created_at.desc()).all()
    return render_template(
        "personnel.html",
        nav_active="personnel",
        sub_active=None,
        employees=employees
    )


@app.route("/personnel/add", methods=["POST"])
@login_required
def add_employee():
    first_name = request.form.get("first_name", "").strip()
    last_name = request.form.get("last_name", "").strip()
    department = request.form.get("department", "").strip()
    salary = request.form.get("salary") or None
    age = request.form.get("age") or None
    address = request.form.get("address") or None

    if not (first_name and last_name and department):
        flash(I18N[get_lang()]["required_missing"], "danger")
        return redirect(url_for("personnel"))

    try:
        salary = float(salary) if salary else None
    except:
        salary = None

    try:
        age = int(age) if age else None
    except:
        age = None

    db.session.add(Employee(
        first_name=first_name,
        last_name=last_name,
        department=department,
        salary=salary,
        age=age,
        address=address
    ))
    db.session.commit()

    flash(I18N[get_lang()]["added_ok"], "success")
    return redirect(url_for("personnel"))


@app.route("/personnel/<int:emp_id>/update", methods=["POST"])
@login_required
def update_employee(emp_id):
    emp = Employee.query.get_or_404(emp_id)

    emp.first_name = request.form.get("first_name", "").strip()
    emp.last_name = request.form.get("last_name", "").strip()
    emp.department = request.form.get("department", "").strip()

    salary = request.form.get("salary") or None
    age = request.form.get("age") or None
    emp.address = request.form.get("address") or None

    try:
        emp.salary = float(salary) if salary else None
    except:
        emp.salary = None

    try:
        emp.age = int(age) if age else None
    except:
        emp.age = None

    if not (emp.first_name and emp.last_name and emp.department):
        flash(I18N[get_lang()]["required_missing"], "danger")
        return redirect(url_for("personnel"))

    db.session.commit()
    flash(I18N[get_lang()]["updated_ok"], "success")
    return redirect(url_for("personnel"))


@app.route("/personnel/<int:emp_id>/delete", methods=["POST"])
@login_required
def delete_employee(emp_id):
    emp = Employee.query.get_or_404(emp_id)
    db.session.delete(emp)
    db.session.commit()
    flash(I18N[get_lang()]["deleted_ok"], "success")
    return redirect(url_for("personnel"))


# UPDATED: allow .xls as well
ALLOWED_EXT = {".xlsx", ".xls", ".csv"}


def allowed_file(fn: str):
    return any(fn.lower().endswith(ext) for ext in ALLOWED_EXT)


@app.route("/personnel/import", methods=["POST"])
@login_required
def import_employees():
    f = request.files.get("file")

    if not f or not allowed_file(f.filename):
        flash(I18N[get_lang()]["bad_file"], "danger")
        return redirect(url_for("personnel"))

    save_path = os.path.join(app.config["UPLOAD_FOLDER"], f.filename)
    f.save(save_path)

    try:
        df = read_table_any(save_path)
    except Exception as e:
        flash(str(e), "danger")
        return redirect(url_for("personnel"))

    df.columns = [c.strip().lower() for c in df.columns]

    if not all(c in df.columns for c in ["first_name", "last_name", "department"]):
        flash(I18N[get_lang()]["required_missing"], "danger")
        return redirect(url_for("personnel"))

    count_imported = 0
    for _, r in df.iterrows():
        fn_val = str(r.get("first_name", "")).strip()
        ln_val = str(r.get("last_name", "")).strip()
        dep_val = str(r.get("department", "")).strip()
        if not (fn_val and ln_val and dep_val):
            continue

        salary_val = (
            float(r["salary"]) if "salary" in df.columns and pd.notna(r["salary"]) else None
        )
        age_val = (
            int(r["age"]) if "age" in df.columns and pd.notna(r["age"]) else None
        )
        address_val = (
            str(r["address"]) if "address" in df.columns and pd.notna(r["address"]) else None
        )

        db.session.add(Employee(
            first_name=fn_val,
            last_name=ln_val,
            department=dep_val,
            salary=salary_val,
            age=age_val,
            address=address_val
        ))
        count_imported += 1

    db.session.commit()
    flash(I18N[get_lang()]["imported_ok"] + f" ({count_imported})", "success")
    return redirect(url_for("personnel"))


@app.route("/download/personnel-template")
@login_required
def download_template():
    xlsx_path = os.path.join("data", "personnel_template.xlsx")
    csv_path = os.path.join("data", "personnel_template.csv")
    if os.path.exists(xlsx_path):
        return send_from_directory("data", "personnel_template.xlsx", as_attachment=True)
    else:
        return send_from_directory("data", "personnel_template.csv", as_attachment=True)


# ---------------------------------------------------------------------
# Dispatch Console (picker/driver dashboard)
# ---------------------------------------------------------------------
@app.route("/personnel/dispatch", methods=["GET"])
@login_required
def dispatch_console():
    """
    داشبورد پیکر / راننده
    """

    today = datetime.utcnow().date()

    active_orders = (
        db.session.query(DispatchOrder, Pharmacy)
        .join(Pharmacy, DispatchOrder.pharmacy_id == Pharmacy.id)
        .filter(
            (DispatchOrder.status.is_(None)) |
            (DispatchOrder.status != "Delivered")
        )
        .filter(
            (DispatchOrder.scheduled_date.is_(None)) |
            (DispatchOrder.scheduled_date == today)
        )
        .order_by(
            DispatchOrder.priority.desc(),
            Pharmacy.city.asc(),
            Pharmacy.name.asc()
        )
        .all()
    )

    picker_progress_rows = []
    for order_obj, pharm in active_orders:
        total_req = sum((it.qty_requested or 0) for it in order_obj.items)
        total_picked = sum((it.qty_picked or 0) for it in order_obj.items)
        pct = 0
        if total_req > 0:
            pct = int(round((total_picked / total_req) * 100))
            if pct > 100:
                pct = 100

        picker_progress_rows.append({
            "picker": order_obj.picker_name or "—",
            "driver": order_obj.driver_name or "—",
            "pharmacy": pharm.name if pharm else "—",
            "order_id": order_obj.id,
            "progress_pct": pct
        })

    packed_orders = [
        (order_obj, pharm)
        for (order_obj, pharm) in active_orders
        if order_obj.status in ("Packed", "EnRoute")
    ]

    packed_orders_sorted = sorted(
        packed_orders,
        key=lambda tup: (tup[1].city or "", tup[0].id)
    )

    optimized_list = []
    for order_obj, pharm in packed_orders_sorted:
        optimized_list.append((order_obj, None))

    seven_days_ago = datetime.utcnow() - pd.Timedelta(days=7)
    delivered_recent = (
        DispatchOrder.query
        .filter(DispatchOrder.delivered_at.isnot(None))
        .filter(DispatchOrder.delivered_at >= seven_days_ago)
        .order_by(DispatchOrder.delivered_at.desc())
        .limit(50)
        .all()
    )

    return render_template(
        "dispatch_console.html",
        nav_active="personnel",
        sub_active="dispatch",

        orders=[ao[0] for ao in active_orders],
        picker_progress=picker_progress_rows,
        optimized_list=optimized_list,
        delivered_recent=delivered_recent,

        employees=Employee.query.all(),
    )


@app.route("/dispatch/<int:order_id>/pick", methods=["POST"])
@login_required
def dispatch_mark_picked(order_id):
    """
    پیکر میگه سفارش بسته‌بندی شد / آماده ارسال شد
    """
    order_obj = DispatchOrder.query.get_or_404(order_id)

    if order_obj.status not in ("Delivered", "Issue"):
        order_obj.status = "Packed"
        picker_name = request.form.get("picker_name", "").strip()
        if picker_name:
            order_obj.picker_name = picker_name
        db.session.commit()
        flash("Order marked as Packed / Ready.", "success")
    else:
        flash("Order already delivered / closed.", "warning")

    return redirect(url_for("dispatch_console"))


@app.route("/dispatch/<int:order_id>/deliver", methods=["POST"])
@login_required
def dispatch_mark_delivered(order_id):
    """
    راننده میگه تحویل شد
    """
    order_obj = DispatchOrder.query.get_or_404(order_id)

    order_obj.status = "Delivered"
    order_obj.delivered_at = dt.utcnow()

    driver_name = request.form.get("driver_name", "").strip()
    if driver_name:
        order_obj.driver_name = driver_name

    db.session.commit()
    flash("Order marked as Delivered.", "success")

    return redirect(url_for("dispatch_console"))


# ---------------------------------------------------------------------
# Inventory: Products CRUD
# ---------------------------------------------------------------------
@app.route("/inventory/products", methods=["GET"])
@login_required
def inventory_products():
    products = Product.query.order_by(Product.created_at.desc()).all()
    return render_template(
        "inventory_products.html",
        nav_active="inventory",
        sub_active="products",
        products=products,
        employees=Employee.query.all()
    )


@app.route("/inventory/products/add", methods=["POST"])
@login_required
def inventory_product_add():
    name = request.form.get("name", "").strip()
    sku = request.form.get("sku", "").strip()
    category = request.form.get("category", "").strip()
    unit = request.form.get("unit", "").strip()

    # NEW fields
    generic_name = (request.form.get("generic_name") or "").strip() or None
    dose         = (request.form.get("dose") or "").strip() or None
    packaging    = (request.form.get("packaging") or "").strip() or None
    product_code = (request.form.get("product_code") or "").strip() or None
    barcode      = (request.form.get("barcode") or "").strip() or None
    batch_no     = (request.form.get("batch_no") or "").strip() or None
    mfg_date     = parse_month(request.form.get("mfg_date"))
    expiry_date  = parse_month(request.form.get("expiry_date"))

    cost_price = request.form.get("cost_price") or None
    sell_price = request.form.get("sell_price") or None
    min_stock = request.form.get("min_stock") or None

    is_active = checkbox_true("is_active")

    if not (name and sku):
        flash("Name and SKU are required.", "danger")
        return redirect(url_for("inventory_products"))

    try:
        cost_price = float(cost_price) if cost_price else None
    except:
        cost_price = None
    try:
        sell_price = float(sell_price) if sell_price else None
    except:
        sell_price = None
    try:
        min_stock = int(min_stock) if min_stock else None
    except:
        min_stock = None

    p = Product(
        name=name,
        sku=sku,
        category=category,
        unit=unit,
        generic_name=generic_name,
        dose=dose,
        packaging=packaging,
        product_code=product_code,
        barcode=barcode,
        batch_no=batch_no,
        mfg_date=mfg_date,
        expiry_date=expiry_date,
        cost_price=cost_price,
        sell_price=sell_price,
        min_stock=min_stock,
        is_active=is_active
    )
    db.session.add(p)
    db.session.commit()

    flash("Product added.", "success")
    return redirect(url_for("inventory_products"))


@app.route("/inventory/products/<int:prod_id>/update", methods=["POST"])
@login_required
def inventory_product_update(prod_id):
    p = Product.query.get_or_404(prod_id)

    p.name = request.form.get("name", "").strip()
    p.sku = request.form.get("sku", "").strip()
    p.category = request.form.get("category", "").strip()
    p.unit = request.form.get("unit", "").strip()

    # NEW fields
    p.generic_name = (request.form.get("generic_name") or "").strip() or None
    p.dose         = (request.form.get("dose") or "").strip() or None
    p.packaging    = (request.form.get("packaging") or "").strip() or None
    p.product_code = (request.form.get("product_code") or "").strip() or None
    p.barcode      = (request.form.get("barcode") or "").strip() or None
    p.batch_no     = (request.form.get("batch_no") or "").strip() or None
    p.mfg_date     = parse_month(request.form.get("mfg_date"))
    p.expiry_date  = parse_month(request.form.get("expiry_date"))

    cost_price = request.form.get("cost_price") or None
    sell_price = request.form.get("sell_price") or None
    min_stock = request.form.get("min_stock") or None
    p.is_active = checkbox_true("is_active")

    try:
        p.cost_price = float(cost_price) if cost_price else None
    except:
        p.cost_price = None
    try:
        p.sell_price = float(sell_price) if sell_price else None
    except:
        p.sell_price = None
    try:
        p.min_stock = int(min_stock) if min_stock else None
    except:
        p.min_stock = None

    if not (p.name and p.sku):
        flash("Name and SKU are required.", "danger")
        return redirect(url_for("inventory_products"))

    db.session.commit()
    flash("Product updated.", "success")
    return redirect(url_for("inventory_products"))


# ---------------------------------------------------------------------
# NEW: Inventory products import (Excel/CSV upsert by SKU) + template download
# ---------------------------------------------------------------------
@app.route("/inventory/products/import", methods=["POST"])
@login_required
def inventory_products_import():
    """
    Import Excel/CSV برای Product با امکان upsert بر اساس SKU
    ستون‌های قابل شناسایی:
      name, sku, category, unit, generic_name, dose, packaging, product_code,
      barcode, batch_no, mfg_date (YYYY-MM یا YYYY-MM-DD),
      expiry_date (YYYY-MM یا YYYY-MM-DD),
      cost_price, sell_price, min_stock, is_active
    """
    f = request.files.get("file")
    update_existing = checkbox_true("update_existing")  # از مودال

    if not f or not allowed_file(f.filename):
        flash(I18N[get_lang()]["bad_file"], "danger")
        return redirect(url_for("inventory_products"))

    save_path = os.path.join(app.config["UPLOAD_FOLDER"], f.filename)
    f.save(save_path)

    try:
        df = read_table_any(save_path)
    except Exception as e:
        flash(str(e), "danger")
        return redirect(url_for("inventory_products"))

    # نرمال‌سازی نام ستون‌ها
    df.columns = [str(c).strip().lower() for c in df.columns]

    # حداقل‌ها
    if not all(c in df.columns for c in ["name", "sku"]):
        flash(I18N[get_lang()]["required_missing"] + " (name, sku)", "danger")
        return redirect(url_for("inventory_products"))

    imported, updated = 0, 0

    for _, r in df.iterrows():
        name = str(r.get("name", "")).strip()
        sku  = str(r.get("sku", "")).strip()

        if not (name and sku):
            continue  # رد سطر ناقص

        # اگر upsert روشن بود، محصول موجود با SKU را پیدا کن
        prod = None
        if update_existing:
            prod = Product.query.filter_by(sku=sku).first()

        # فیلدهای اختیاری
        def sget(key):
            return (str(r.get(key)).strip() if key in df.columns and pd.notna(r.get(key)) else None)

        def fget(key):
            if key in df.columns and pd.notna(r.get(key)):
                try:
                    return float(r.get(key))
                except:
                    return None
            return None

        def iget(key):
            if key in df.columns and pd.notna(r.get(key)):
                try:
                    return int(r.get(key))
                except:
                    return None
            return None

        # is_active می‌تواند 0/1, true/false, on/off باشد
        def bget(key):
            if key in df.columns:
                v = r.get(key)
                if isinstance(v, (int, float)):
                    try:
                        return bool(int(v))
                    except Exception:
                        return None
                if isinstance(v, str):
                    return v.strip().lower() in ("1", "true", "on", "yes", "y")
            return None

        # تاریخ‌ها (قبول رشته/تایم‌استمپ/ماه)
        mfg_date_val    = parse_date_cell(r.get("mfg_date")) if "mfg_date" in df.columns else None
        expiry_date_val = parse_date_cell(r.get("expiry_date")) if "expiry_date" in df.columns else None

        data = {
            "name": name,
            "sku": sku,
            "category": sget("category"),
            "unit": sget("unit"),
            "generic_name": sget("generic_name"),
            "dose": sget("dose"),
            "packaging": sget("packaging"),
            "product_code": sget("product_code"),
            "barcode": sget("barcode"),
            "batch_no": sget("batch_no"),
            "mfg_date": mfg_date_val,
            "expiry_date": expiry_date_val,
            "cost_price": fget("cost_price"),
            "sell_price": fget("sell_price"),
            "min_stock": iget("min_stock"),
        }
        is_active_val = bget("is_active")

        if prod:  # update
            for k, v in data.items():
                setattr(prod, k, v)
            if is_active_val is not None:
                prod.is_active = is_active_val
            updated += 1
        else:     # insert
            prod = Product(**data)
            if is_active_val is not None:
                prod.is_active = is_active_val
            db.session.add(prod)
            imported += 1

    db.session.commit()
    flash(I18N[get_lang()]["imported_ok"] + f" (+{imported} / ~{updated} updated)", "success")
    return redirect(url_for("inventory_products"))


@app.route("/download/product-template")
@login_required
def download_product_template():
    """
    تمپلیت خالی محصولات را برمی‌گرداند.
    اگر فایل نبود، همان‌جا می‌سازد (xlsx و csv).
    """
    data_dir = "data"
    os.makedirs(data_dir, exist_ok=True)
    xlsx_name = "product_template.xlsx"
    csv_name  = "product_template.csv"
    xlsx_path = os.path.join(data_dir, xlsx_name)
    csv_path  = os.path.join(data_dir, csv_name)

    if not os.path.exists(xlsx_path) or not os.path.exists(csv_path):
        cols = [
            "name","sku","category","unit",
            "generic_name","dose","packaging","product_code",
            "barcode","batch_no","mfg_date","expiry_date",
            "cost_price","sell_price","min_stock","is_active"
        ]
        # یک سطر نمونه برای راهنمایی
        sample = [{
            "name": "Paracetamol 500mg",
            "sku": "PCM-500",
            "category": "OTC",
            "unit": "box",
            "generic_name": "Paracetamol",
            "dose": "500mg",
            "packaging": "box",
            "product_code": "P500-OTC",
            "barcode": "1234567890123",
            "batch_no": "BCH-001",
            "mfg_date": "2025-01",
            "expiry_date": "2027-01",
            "cost_price": 1.50,
            "sell_price": 2.20,
            "min_stock": 500,
            "is_active": 1
        }]
        df = pd.DataFrame(sample, columns=cols)
        # ذخیره
        try:
            df.to_excel(xlsx_path, index=False)
        except Exception as e:
            print("save xlsx failed:", e)
        try:
            df.to_csv(csv_path, index=False)
        except Exception as e:
            print("save csv failed:", e)

    # ترجیحاً xlsx بده
    if os.path.exists(xlsx_path):
        return send_from_directory(data_dir, xlsx_name, as_attachment=True)
    return send_from_directory(data_dir, csv_name, as_attachment=True)


# ---------------------------------------------------------------------
# Inventory Stock view + Fulfill / movement
# ---------------------------------------------------------------------
def apply_stock_change(product_id, location, batch, expiry_date, delta_qty):
    """
    Update/insert StockLevel row for (product+location+batch+expiry)
    and increment quantity by delta_qty.
    """
    lvl = (StockLevel.query
           .filter_by(product_id=product_id,
                      location=location,
                      batch=batch,
                      expiry_date=expiry_date)
           .first())
    if not lvl:
        lvl = StockLevel(
            product_id=product_id,
            location=location,
            batch=batch,
            expiry_date=expiry_date,
            quantity=0,
            is_active=True,
            fulfilled=False,
        )
        db.session.add(lvl)

    lvl.quantity = (lvl.quantity or 0) + delta_qty
    if lvl.quantity < 0:
        lvl.quantity = 0
    db.session.flush()


@app.route("/inventory/stock", methods=["GET"])
@login_required
def inventory_stock():
    """
    موجودی انبار.
    active_rows = هنوز fulfill نشده
    done_rows   = fulfill شده
    همچنین برای هر محصول جمع کل موجودی فعال حساب می‌کنیم.
    """
    all_rows = (
        db.session.query(StockLevel, Product)
        .join(Product, StockLevel.product_id == Product.id)
        .order_by(Product.name.asc(), StockLevel.location.asc())
        .all()
    )

    active_rows = []
    done_rows = []

    product_totals = {}

    for lvl, prod in all_rows:
        if not lvl.fulfilled:
            active_rows.append((lvl, prod))
            product_totals[prod.id] = product_totals.get(prod.id, 0) + (lvl.quantity or 0)
        else:
            done_rows.append((lvl, prod))

    products = (
        Product.query
        .filter_by(is_active=True)
        .order_by(Product.name.asc())
        .all()
    )

    return render_template(
        "inventory_stock.html",
        nav_active="inventory",
        sub_active="stock",
        active_rows=active_rows,
        done_rows=done_rows,
        products=products,
        product_totals=product_totals,
        employees=Employee.query.all()
    )


@app.route("/inventory/stock/<int:level_id>/fulfill", methods=["POST"])
@login_required
def inventory_fulfill(level_id):
    """
    مارک کردن یه ردیف استاک به عنوان fulfill شده / ارسال شده.
    """
    lvl = StockLevel.query.get_or_404(level_id)
    lvl.fulfilled = True
    db.session.commit()
    flash("Marked as sent / fulfilled.", "success")
    return redirect(url_for("inventory_stock"))


@app.route("/inventory/move", methods=["POST"])
@login_required
def inventory_move():
    """
    ثبت حرکت موجودی (inbound / outbound / adjust)
    و آپدیت موجودی و لاگ کردنش در StockMovement.
    """
    product_id = request.form.get("product_id")
    movement_type = request.form.get("movement_type")  # inbound/outbound/adjust
    location = request.form.get("location", "").strip()
    qty_raw = request.form.get("quantity", "0")
    reason = request.form.get("reason", "").strip()

    batch = request.form.get("batch", "").strip() or None
    expiry_raw = request.form.get("expiry_date", "").strip() or None

    buyer_name = request.form.get("buyer_name", "").strip() or None
    sale_date_raw = request.form.get("sale_date", "").strip() or None

    try:
        product_id = int(product_id)
    except:
        flash("Invalid product.", "danger")
        return redirect(url_for("inventory_stock"))

    try:
        qty = int(qty_raw)
    except:
        qty = 0

    expiry_date = None
    if expiry_raw:
        try:
            expiry_date = dt.strptime(expiry_raw, "%Y-%m-%d").date()
        except:
            expiry_date = None

    sale_date = None
    if sale_date_raw:
        try:
            sale_date = dt.strptime(sale_date_raw, "%Y-%m-%d")
        except:
            sale_date = None

    if movement_type == "inbound":
        delta = qty
    elif movement_type == "outbound":
        delta = -qty
    else:
        delta = qty  # adjust

    if delta == 0:
        flash("Quantity is zero.", "warning")
        return redirect(url_for("inventory_stock"))

    mv = StockMovement(
        product_id=product_id,
        movement_type=movement_type,
        quantity=delta,
        location=location,
        reason=reason,
        buyer_name=buyer_name if movement_type == "outbound" else None,
        sale_date=sale_date if movement_type == "outbound" else None,
    )
    db.session.add(mv)

    apply_stock_change(
        product_id=product_id,
        location=location,
        batch=batch,
        expiry_date=expiry_date,
        delta_qty=delta
    )

    db.session.commit()

    flash("Stock movement recorded.", "success")
    return redirect(url_for("inventory_stock"))


# ---------------------------------------------------------------------
# Inventory reports
# ---------------------------------------------------------------------
@app.route("/inventory/reports", methods=["GET", "POST"])
@login_required
def inventory_reports():
    """
    گزارش فروش خروجی‌ها (outbound) در بازه
    """
    start_raw = request.values.get("start_date", "")
    end_raw = request.values.get("end_date", "")

    nowdt = datetime.utcnow()

    default_start = (
        nowdt.replace(hour=0, minute=0, second=0, microsecond=0)
        - pd.Timedelta(days=30)
    )
    default_end = nowdt

    try:
        start_date = dt.strptime(start_raw, "%Y-%m-%d")
    except:
        start_date = default_start

    try:
        end_date = dt.strptime(end_raw, "%Y-%m-%d")
        end_date = end_date.replace(hour=23, minute=59, second=59)
    except:
        end_date = default_end

    base_q = (
        db.session.query(StockMovement, Product)
        .join(Product, StockMovement.product_id == Product.id)
        .filter(StockMovement.movement_type == "outbound")
        .filter(StockMovement.created_at >= start_date)
        .filter(StockMovement.created_at <= end_date)
    )

    rows = base_q.all()

    total_units_sold = 0
    total_value_sold = 0.0
    buyers_set = set()

    buyers_map = {}   # buyer_name -> {qty, value}
    product_map = {}  # product_id -> {name, sku, qty, value}

    for mv, prod in rows:
        qty = abs(mv.quantity)  # outbound منفی ثبت میشه
        if qty == 0:
            continue

        est_value = (prod.sell_price or 0.0) * qty

        total_units_sold += qty
        total_value_sold += est_value

        if mv.buyer_name:
            buyers_set.add(mv.buyer_name)
            if mv.buyer_name not in buyers_map:
                buyers_map[mv.buyer_name] = {"qty": 0, "value": 0.0}
            buyers_map[mv.buyer_name]["qty"] += qty
            buyers_map[mv.buyer_name]["value"] += est_value

        pid = prod.id
        if pid not in product_map:
            product_map[pid] = {
                "name": prod.name,
                "sku": prod.sku,
                "qty": 0,
                "value": 0.0,
            }
        product_map[pid]["qty"] += qty
        product_map[pid]["value"] += est_value

    top_buyers = sorted(
        buyers_map.items(),
        key=lambda item: item[1]["value"],
        reverse=True
    )[:10]

    top_products = sorted(
        product_map.items(),
        key=lambda item: item[1]["qty"],
        reverse=True
    )[:10]

    summary = {
        "total_units_sold": total_units_sold,
        "total_value_sold": total_value_sold,
        "unique_buyers": len(buyers_set),
        "top_buyer_name": top_buyers[0][0] if top_buyers else None,
    }

    return render_template(
        "inventory_reports.html",
        nav_active="inventory",
        sub_active="reports",
        start_date=start_date.strftime("%Y-%m-%d"),
        end_date=end_date.strftime("%Y-%m-%d"),
        summary=summary,
        top_buyers=top_buyers,
        top_products=top_products,
        employees=Employee.query.all()
    )


# ---------------------------------------------------------------------
# Finance routes (NEW)
# ---------------------------------------------------------------------

@app.route("/finance", methods=["GET"])
@login_required
def finance():
    # read from DB
    expenses = FactoryExpense.query.order_by(FactoryExpense.spent_date.desc()).limit(50).all()
    bills = Bill.query.order_by(Bill.created_at.desc()).limit(50).all()
    maints = MaintenanceRecord.query.order_by(MaintenanceRecord.maintenance_date.desc()).limit(50).all()

    payroll_rows = (
        db.session.query(Payroll, Employee)
        .join(Employee, Payroll.employee_id == Employee.id)
        .order_by(Payroll.created_at.desc())
        .limit(50)
        .all()
    )

    return render_template(
        "finance.html",
        nav_active="finance",
        sub_active=None,

        expenses=expenses,
        bills=bills,
        maints=maints,
        payroll_rows=payroll_rows,

        employees=Employee.query.all(),  # also for sidebar + payroll <select>
    )


@app.route("/finance/expense/add", methods=["POST"])
@login_required
def finance_add_expense():
    category = request.form.get("category", "").strip()
    description = request.form.get("description", "").strip()
    amount = request.form.get("amount", "0").strip()
    spent_date_raw = request.form.get("spent_date", "").strip()
    note = request.form.get("note", "").strip()

    try:
        amount_val = float(amount)
    except:
        amount_val = 0.0

    try:
        sd = dt.strptime(spent_date_raw, "%Y-%m-%d").date() if spent_date_raw else date.today()
    except:
        sd = date.today()

    row = FactoryExpense(
        category=category or "General",
        description=description or None,
        amount=amount_val,
        spent_date=sd,
        note=note or None
    )
    db.session.add(row)
    db.session.commit()

    flash("Expense added.", "success")
    return redirect(url_for("finance"))


@app.route("/finance/bill/add", methods=["POST"])
@login_required
def finance_add_bill():
    vendor = request.form.get("vendor", "").strip()
    description = request.form.get("description", "").strip()
    amount_due = request.form.get("amount_due", "0").strip()
    due_date_raw = request.form.get("due_date", "").strip()

    try:
        amount_val = float(amount_due)
    except:
        amount_val = 0.0

    try:
        dd = dt.strptime(due_date_raw, "%Y-%m-%d").date() if due_date_raw else None
    except:
        dd = None

    row = Bill(
        vendor=vendor or "Unknown",
        description=description or None,
        amount_due=amount_val,
        due_date=dd,
        is_paid=False
    )
    db.session.add(row)
    db.session.commit()

    flash("Bill added.", "success")
    return redirect(url_for("finance"))


@app.route("/finance/bill/<int:bill_id>/pay", methods=["POST"])
@login_required
def finance_mark_bill_paid(bill_id):
    bill = Bill.query.get_or_404(bill_id)
    bill.is_paid = True
    db.session.commit()
    flash("Bill marked as paid.", "success")
    return redirect(url_for("finance"))


@app.route("/finance/maintenance/add", methods=["POST"])
@login_required
def finance_add_maintenance():
    asset_name = request.form.get("asset_name", "").strip()
    issue_desc = request.form.get("issue_desc", "").strip()
    amount_raw = request.form.get("amount", "").strip()
    maintenance_date_raw = request.form.get("maintenance_date", "").strip()
    status = request.form.get("status", "").strip()

    try:
        amount_val = float(amount_raw) if amount_raw else None
    except:
        amount_val = None

    try:
        md = dt.strptime(maintenance_date_raw, "%Y-%m-%d").date() if maintenance_date_raw else date.today()
    except:
        md = date.today()

    row = MaintenanceRecord(
        asset_name=asset_name or "Equipment",
        issue_desc=issue_desc or None,
        amount=amount_val,
        maintenance_date=md,
        status=status or "Done"
    )
    db.session.add(row)
    db.session.commit()

    flash("Maintenance record added.", "success")
    return redirect(url_for("finance"))


@app.route("/finance/payroll/add", methods=["POST"])
@login_required
def finance_add_payroll():
    employee_id = request.form.get("employee_id", "").strip()
    period_month = request.form.get("period_month", "").strip()
    gross = request.form.get("gross_amount", "0").strip()
    net = request.form.get("net_amount", "0").strip()
    paid_date_raw = request.form.get("paid_date", "").strip()

    try:
        emp_id_val = int(employee_id)
    except:
        flash("Invalid employee.", "danger")
        return redirect(url_for("finance"))

    try:
        gross_val = float(gross)
    except:
        gross_val = 0.0
    try:
        net_val = float(net)
    except:
        net_val = 0.0

    try:
        pdv = dt.strptime(paid_date_raw, "%Y-%m-%d").date() if paid_date_raw else None
    except:
        pdv = None

    row = Payroll(
        employee_id=emp_id_val,
        period_month=period_month or dt.utcnow().strftime("%Y-%m"),
        gross_amount=gross_val,
        net_amount=net_val,
        paid_date=pdv
    )
    db.session.add(row)
    db.session.commit()

    flash("Payroll row added.", "success")
    return redirect(url_for("finance"))


# ---------------------------------------------------------------------
# Other sections
# ---------------------------------------------------------------------
@app.route("/support")
@login_required
def support():
    return render_template(
        "support.html",
        nav_active="support",
        sub_active=None,
        employees=Employee.query.all()
    )


@app.route("/contact")
@login_required
def contact():
    return render_template(
        "section.html",
        title_key="contact",
        nav_active="contact",
        sub_active=None,
        employees=Employee.query.all()
    )


# ---------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------
if __name__ == "__main__":
    app.run(debug=True)
