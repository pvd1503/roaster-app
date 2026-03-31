import uuid
from django.db import models
from django.conf import settings
from django.utils import timezone


class GreenBeanLot(models.Model):
    """Green coffee bean inventory lot — FIFO by import_date."""
    
    origin = models.CharField(max_length=200, verbose_name='Xuất xứ')
    supplier = models.CharField(max_length=200, verbose_name='Nhà cung cấp')
    lot_code = models.CharField(max_length=50, unique=True, verbose_name='Mã lô')
    import_date = models.DateField(verbose_name='Ngày nhập')
    quantity_kg = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Số lượng (kg)')
    remaining_quantity_kg = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Tồn kho (kg)')
    price_per_kg = models.DecimalField(max_digits=10, decimal_places=0, verbose_name='Giá/kg (VNĐ)')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'green_bean_lots'
        ordering = ['import_date']
        verbose_name = 'Lô Nhân Xanh'
        verbose_name_plural = 'Lô Nhân Xanh'
    
    def __str__(self):
        return f"{self.lot_code} - {self.origin} ({self.remaining_quantity_kg}kg remaining)"
    
    def save(self, *args, **kwargs):
        # Set remaining = quantity on first save
        if not self.pk and not self.remaining_quantity_kg:
            self.remaining_quantity_kg = self.quantity_kg
        super().save(*args, **kwargs)


class Machine(models.Model):
    """Roasting machine."""
    
    name = models.CharField(
        max_length=100, verbose_name='Tên máy')
    max_capacity_per_day_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Công suất tối đa/ngày (kg)')
    batch_capacity_kg = models.DecimalField(
        max_digits=6, decimal_places=2, default=0,
        verbose_name='Công suất/mẻ (kg)')
    cycle_time_minutes = models.IntegerField(
        default=20,
        verbose_name='Thời gian/mẻ (phút)')
    daily_hours = models.IntegerField(
        default=10,
        verbose_name='Giờ vận hành/ngày')
    color = models.CharField(
        max_length=50, blank=True, default='',
        verbose_name='Màu sắc')
    image_path = models.CharField(
        max_length=300, blank=True, default='',
        verbose_name='Đường dẫn ảnh')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'machines'
        verbose_name = 'Máy Rang'
        verbose_name_plural = 'Máy Rang'
    
    def __str__(self):
        return self.name

    @property
    def max_batches_per_day(self):
        if self.cycle_time_minutes <= 0:
            return 0
        return (self.daily_hours * 60) // self.cycle_time_minutes

    @property
    def max_monthly_capacity_kg(self):
        """Max capacity assuming 26 working days."""
        return float(self.max_capacity_per_day_kg) * 26


class MaintenanceLog(models.Model):
    """Maintenance/repair log for machines."""

    TYPE_CHOICES = [
        ('repair', '🔧 Sửa chữa / Thay thế'),
        ('gas', '⛽ Mua thêm gas'),
        ('equipment', '🛠️ Mua thiết bị'),
    ]

    machine = models.ForeignKey(
        Machine, on_delete=models.CASCADE,
        related_name='maintenance_logs',
        verbose_name='Máy')
    log_type = models.CharField(
        max_length=20, choices=TYPE_CHOICES,
        verbose_name='Loại')
    log_date = models.DateField(
        verbose_name='Ngày')
    description = models.TextField(
        verbose_name='Mô tả chi tiết')
    cost = models.DecimalField(
        max_digits=12, decimal_places=0,
        default=0, verbose_name='Chi phí (VNĐ)')
    quantity = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Số lượng')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Người tạo')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'maintenance_logs'
        ordering = ['-log_date', '-created_at']
        verbose_name = 'Lịch Sử Bảo Trì'
        verbose_name_plural = 'Lịch Sử Bảo Trì'

    def __str__(self):
        return f"{self.machine.name} - {self.get_log_type_display()} - {self.log_date}"


class RoastBatch(models.Model):
    """A single roasting batch record."""
    
    batch_code = models.CharField(
        max_length=20, unique=True,
        editable=False, verbose_name='Mã batch')
    roast_date = models.DateField(verbose_name='Ngày rang')
    machine = models.ForeignKey(
        Machine, on_delete=models.PROTECT,
        verbose_name='Máy rang')
    roaster = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='roast_batches',
        verbose_name='Nhân viên rang')

    # Green → Roasted
    green_coffee_source = models.CharField(
        max_length=300, blank=True, default='',
        verbose_name='Nhân xanh nguồn')
    roasted_product_name = models.CharField(
        max_length=300, blank=True, default='',
        verbose_name='Tên sản phẩm rang')
    green_bean_used_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Nhân xanh sử dụng (kg)')
    roasted_output_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Thành phẩm (kg)')
    loss_percent = models.DecimalField(
        max_digits=5, decimal_places=2,
        editable=False, default=0,
        verbose_name='Hao hụt (%)')
    yield_percent = models.DecimalField(
        max_digits=5, decimal_places=2,
        editable=False, default=0,
        verbose_name='Yield (%)')
    
    # QC
    qc_score = models.IntegerField(
        default=0, verbose_name='Điểm QC (0-100)')
    qc_note = models.TextField(
        blank=True, default='',
        verbose_name='Ghi chú QC')
    
    # Roast Profile
    profile_name = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Profile rang')
    temperature_start = models.IntegerField(
        default=0, verbose_name='Nhiệt độ đầu (°C)')
    temperature_end = models.IntegerField(
        default=0, verbose_name='Nhiệt độ cuối (°C)')
    roast_duration = models.IntegerField(
        default=0, verbose_name='Thời gian rang (phút)')
    
    # QR
    qr_code_path = models.CharField(
        max_length=500, blank=True, default='')
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'roast_batches'
        ordering = ['-roast_date', '-created_at']
        verbose_name = 'Mẻ Rang'
        verbose_name_plural = 'Mẻ Rang'
    
    def __str__(self):
        return f"{self.batch_code} - {self.roast_date}"
    
    @staticmethod
    def convert_green_to_roasted(name):
        """Convert green coffee name to roasted name."""
        if not name:
            return ''
        prefixes = ['Green_', 'GREEN_', 'green_']
        for p in prefixes:
            if name.startswith(p):
                return 'Roasted_' + name[len(p):]
        return 'Roasted_' + name
    
    def save(self, *args, **kwargs):
        # Auto-generate batch_code
        if not self.batch_code:
            ds = self.roast_date.strftime('%Y%m%d')
            n = RoastBatch.objects.filter(
                roast_date=self.roast_date
            ).count() + 1
            self.batch_code = f"RB-{ds}-{n:03d}"
        
        # Auto-convert green → roasted
        if self.green_coffee_source and not self.roasted_product_name:
            self.roasted_product_name = (
                self.convert_green_to_roasted(
                    self.green_coffee_source))
        
        # Auto-calculate loss + yield
        if self.green_bean_used_kg and self.green_bean_used_kg > 0:
            self.loss_percent = (
                (self.green_bean_used_kg - self.roasted_output_kg)
                / self.green_bean_used_kg * 100)
            self.yield_percent = (
                self.roasted_output_kg
                / self.green_bean_used_kg * 100)
        
        super().save(*args, **kwargs)


class ProductionCost(models.Model):
    """Daily/batch production costs."""
    
    date = models.DateField(verbose_name='Ngày')
    packaging_cost = models.DecimalField(max_digits=12, decimal_places=0, default=0, verbose_name='Chi phí đóng gói')
    electricity_cost = models.DecimalField(max_digits=12, decimal_places=0, default=0, verbose_name='Chi phí điện')
    tool_cost = models.DecimalField(max_digits=12, decimal_places=0, default=0, verbose_name='Chi phí dụng cụ')
    bonus_cost = models.DecimalField(max_digits=12, decimal_places=0, default=0, verbose_name='Chi phí thưởng')
    other_cost = models.DecimalField(max_digits=12, decimal_places=0, default=0, verbose_name='Chi phí khác')
    related_batch = models.ForeignKey(
        RoastBatch, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='costs', verbose_name='Batch liên quan'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'production_costs'
        ordering = ['-date']
        verbose_name = 'Chi Phí Sản Xuất'
        verbose_name_plural = 'Chi Phí Sản Xuất'
    
    def __str__(self):
        return f"Cost {self.date}"
    
    @property
    def total(self):
        return self.packaging_cost + self.electricity_cost + self.tool_cost + self.bonus_cost + self.other_cost


class InventoryLedger(models.Model):
    """Audit trail for all inventory movements."""
    
    TYPE_CHOICES = [
        ('IN', 'Nhập kho'),
        ('OUT', 'Xuất kho'),
    ]
    
    type = models.CharField(max_length=3, choices=TYPE_CHOICES, verbose_name='Loại')
    reference_id = models.CharField(max_length=100, verbose_name='Tham chiếu')
    reference_type = models.CharField(max_length=50, default='', verbose_name='Loại tham chiếu')
    quantity = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Số lượng (kg)')
    note = models.TextField(blank=True, default='', verbose_name='Ghi chú')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'inventory_ledger'
        ordering = ['-created_at']
        verbose_name = 'Sổ Kho'
        verbose_name_plural = 'Sổ Kho'
    
    def __str__(self):
        return f"{self.type} - {self.quantity}kg - {self.reference_id}"


class BatchGreenBeanUsage(models.Model):
    """Tracks which green bean lots were used for each batch (FIFO detail)."""
    
    batch = models.ForeignKey(RoastBatch, on_delete=models.CASCADE, related_name='bean_usages')
    green_bean_lot = models.ForeignKey(GreenBeanLot, on_delete=models.PROTECT, related_name='batch_usages')
    quantity_used_kg = models.DecimalField(max_digits=10, decimal_places=2)
    price_per_kg = models.DecimalField(max_digits=10, decimal_places=0)
    
    class Meta:
        db_table = 'batch_green_bean_usage'
    
    def __str__(self):
        return f"{self.batch.batch_code} ← {self.green_bean_lot.lot_code}: {self.quantity_used_kg}kg"
    
    @property
    def cost(self):
        return self.quantity_used_kg * self.price_per_kg


# ── Product Catalog (Danh mục sản phẩm) ────────

class Product(models.Model):
    """Master product catalog — set up once, never re-enter.
    Each product can have multiple variants (bag types)."""

    TYPE_CHOICES = [
        ('single', 'Single Origin'),
        ('blend', 'Blend'),
    ]

    code = models.CharField(
        max_length=20, unique=True,
        editable=False, verbose_name='Mã sản phẩm')
    name = models.CharField(
        max_length=300, verbose_name='Tên sản phẩm')
    product_type = models.CharField(
        max_length=10, choices=TYPE_CHOICES,
        verbose_name='Loại')
    is_seasonal = models.BooleanField(
        default=False, verbose_name='Sản phẩm theo mùa')
    is_active = models.BooleanField(
        default=True, verbose_name='Đang kinh doanh')
    description = models.TextField(
        blank=True, default='',
        verbose_name='Mô tả')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'products'
        ordering = ['name']
        verbose_name = 'Sản Phẩm'
        verbose_name_plural = 'Danh Mục Sản Phẩm'

    def __str__(self):
        return f"{self.code} — {self.name}"

    def save(self, *args, **kwargs):
        if not self.code:
            n = Product.objects.count() + 1
            self.code = f"SP-{n:03d}"
        super().save(*args, **kwargs)

    @property
    def variant_count(self):
        return self.variants.count()


class ProductVariant(models.Model):
    """Each bag type of a Product = 1 SKU.
    Contains GTIN + SCM item code for auto-matching PO."""

    BAG_CHOICES = [
        ('5kg', 'Túi 5kg'),
        ('1kg', 'Túi 1kg'),
        ('200g', 'Túi 200g'),
        ('125g', 'Túi 125g'),
        ('dripbag', 'Dripbag'),
    ]
    BAG_WEIGHTS = {
        '5kg': 5.0,
        '1kg': 1.0,
        '200g': 0.2,
        '125g': 0.125,
        'dripbag': 0.012,
    }

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE,
        related_name='variants',
        verbose_name='Sản phẩm')
    bag_type = models.CharField(
        max_length=10, choices=BAG_CHOICES,
        verbose_name='Quy cách')
    gtin = models.CharField(
        max_length=14, blank=True, default='',
        verbose_name='Mã GTIN',
        help_text='Mã barcode 8-14 số')
    scm_item_code = models.CharField(
        max_length=50, blank=True, default='',
        verbose_name='Mã hàng SCM',
        help_text='Dùng để tự nhận PO từ SCM')
    scm_item_name = models.CharField(
        max_length=300, blank=True, default='',
        verbose_name='Tên hàng SCM',
        help_text='Tên hiển thị trên PO (tham khảo)')
    is_active = models.BooleanField(
        default=True, verbose_name='Đang bán')

    class Meta:
        db_table = 'product_variants'
        unique_together = [('product', 'bag_type')]
        verbose_name = 'Biến Thể SP'
        verbose_name_plural = 'Biến Thể SP'

    def __str__(self):
        return f"{self.product.name} ({self.get_bag_type_display()})"

    @property
    def weight_kg(self):
        return self.BAG_WEIGHTS.get(self.bag_type, 0)

    @property
    def display_name(self):
        return f"{self.product.name} — {self.get_bag_type_display()}"


# ── Recipe (Công thức chế biến) ──────────

class Recipe(models.Model):
    """BOM for producing one unit of a Product/Variant.
    Mirrors SCM 'Công thức chế biến'."""

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE,
        related_name='recipes',
        verbose_name='Sản phẩm')
    variant = models.ForeignKey(
        ProductVariant, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='recipes',
        verbose_name='Biến thể',
        help_text='Nếu công thức chỉ áp dụng cho 1 biến thể')
    effective_date = models.DateField(
        verbose_name='Ngày áp dụng')
    is_active = models.BooleanField(
        default=True, verbose_name='Đang sử dụng')
    note = models.TextField(
        blank=True, default='',
        verbose_name='Ghi chú')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'recipes'
        ordering = ['product__name', '-effective_date']
        verbose_name = 'Công Thức'
        verbose_name_plural = 'Công Thức Chế Biến'

    def __str__(self):
        v = f' ({self.variant.get_bag_type_display()})' if self.variant else ''
        return f'{self.product.name}{v}'

    @property
    def item_count(self):
        return self.items.count()

    @property
    def display_name(self):
        v = f' — {self.variant.get_bag_type_display()}' if self.variant else ''
        return f'{self.product.name}{v}'


class RecipeItem(models.Model):
    """One material line in a recipe BOM."""

    MATERIAL_TYPE_CHOICES = [
        ('coffee', 'Cà phê rang'),
        ('packaging', 'Bao bì'),
        ('other', 'Khác'),
    ]
    UNIT_CHOICES = [
        ('Kg', 'Kg'),
        ('Cái', 'Cái'),
        ('Túi', 'Túi'),
        ('Cuộn', 'Cuộn'),
        ('Hộp', 'Hộp'),
        ('Món', 'Món'),
    ]

    recipe = models.ForeignKey(
        Recipe, on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Công thức')
    material_type = models.CharField(
        max_length=20, choices=MATERIAL_TYPE_CHOICES,
        default='coffee',
        verbose_name='Loại NVL')
    material_code = models.CharField(
        max_length=50, blank=True, default='',
        verbose_name='Mã NVL')
    material_name = models.CharField(
        max_length=300,
        verbose_name='Tên nguyên vật liệu')
    quantity = models.DecimalField(
        max_digits=10, decimal_places=4,
        verbose_name='Số lượng')
    unit = models.CharField(
        max_length=20, choices=UNIT_CHOICES,
        default='Kg',
        verbose_name='Đơn vị tính')

    class Meta:
        db_table = 'recipe_items'
        ordering = ['material_type', 'material_name']
        verbose_name = 'Nguyên Vật Liệu'
        verbose_name_plural = 'Nguyên Vật Liệu'

    def __str__(self):
        return f'{self.material_name} — {self.quantity} {self.unit}'


# ── Finished Product (Kho Thành Phẩm) ──────────

class FinishedProduct(models.Model):
    """A finished product created by blending or
    single-origin conversion from roasted batches."""

    BLEND_CHOICES = Product.TYPE_CHOICES

    code = models.CharField(
        max_length=20, unique=True,
        editable=False, verbose_name='Mã thành phẩm')
    name = models.CharField(
        max_length=300, verbose_name='Tên sản phẩm')
    blend_type = models.CharField(
        max_length=10, choices=BLEND_CHOICES,
        verbose_name='Loại')
    total_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Tổng kg')
    unpackaged_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Chưa đóng gói (kg)')
    product = models.ForeignKey(
        Product, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='finished_products',
        verbose_name='Sản phẩm (catalog)')
    gtin = models.CharField(
        max_length=14, blank=True, default='',
        verbose_name='Mã GTIN',
        help_text='Mã barcode 8-14 số cho xuất bán ngoài')
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Người tạo')

    class Meta:
        db_table = 'finished_products'
        ordering = ['-created_at']
        verbose_name = 'Thành Phẩm'
        verbose_name_plural = 'Thành Phẩm'

    def __str__(self):
        return f"{self.code} — {self.name}"

    def save(self, *args, **kwargs):
        if not self.code:
            ds = timezone.localdate().strftime('%Y%m%d')
            n = FinishedProduct.objects.filter(
                code__startswith=f'FP-{ds}').count() + 1
            self.code = f"FP-{ds}-{n:03d}"
        super().save(*args, **kwargs)

    @property
    def packaged_kg(self):
        return float(self.total_kg) - float(
            self.unpackaged_kg)


class FinishedProductSource(models.Model):
    """Links a FinishedProduct to source
    RoastBatch(es) with blend percentages."""

    finished_product = models.ForeignKey(
        FinishedProduct, on_delete=models.CASCADE,
        related_name='sources',
        verbose_name='Thành phẩm')
    roast_batch = models.ForeignKey(
        RoastBatch, on_delete=models.PROTECT,
        verbose_name='Mẻ rang nguồn')
    percentage = models.DecimalField(
        max_digits=5, decimal_places=1,
        verbose_name='Tỷ lệ (%)')
    kg_used = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Kg sử dụng')

    class Meta:
        db_table = 'finished_product_sources'
        verbose_name = 'Nguồn Nguyên Liệu'
        verbose_name_plural = 'Nguồn Nguyên Liệu'

    def __str__(self):
        return (f"{self.finished_product.code} ← "
                f"{self.roast_batch.batch_code}: "
                f"{self.percentage}%")


class PackagingRecord(models.Model):
    """Tracks packaging of finished products."""

    BAG_CHOICES = ProductVariant.BAG_CHOICES
    BAG_WEIGHTS = ProductVariant.BAG_WEIGHTS

    finished_product = models.ForeignKey(
        FinishedProduct, on_delete=models.CASCADE,
        related_name='packaging_records',
        verbose_name='Thành phẩm')
    bag_type = models.CharField(
        max_length=10, choices=BAG_CHOICES,
        verbose_name='Loại túi')
    quantity = models.IntegerField(
        verbose_name='Số lượng túi')
    total_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Tổng kg')
    packed_date = models.DateField(
        verbose_name='Ngày đóng gói')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Người đóng gói')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'packaging_records'
        ordering = ['-packed_date', '-created_at']
        verbose_name = 'Đóng Gói'
        verbose_name_plural = 'Đóng Gói'

    def __str__(self):
        return (f"{self.finished_product.code} → "
                f"{self.quantity}x "
                f"{self.get_bag_type_display()}")

    def save(self, *args, **kwargs):
        w = self.BAG_WEIGHTS.get(self.bag_type, 0)
        self.total_kg = round(w * self.quantity, 2)
        super().save(*args, **kwargs)


# ── 3-Tier Inventory: RoastedCoffeeLot → PackagedProductStock ──

class RoastedCoffeeLot(models.Model):
    """Roasted coffee lot — output of roasting, input to packaging.
    Can be single-origin (1 batch) or blend (multiple batches)."""

    BLEND_CHOICES = Product.TYPE_CHOICES

    code = models.CharField(
        max_length=20, unique=True,
        editable=False, verbose_name='Mã lô rang')
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT,
        related_name='roasted_lots',
        verbose_name='Sản phẩm (catalog)')
    blend_type = models.CharField(
        max_length=10, choices=BLEND_CHOICES,
        verbose_name='Loại')
    total_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Tổng kg')
    remaining_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Còn lại (kg)')
    note = models.TextField(
        blank=True, default='',
        verbose_name='Ghi chú')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Người tạo')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'roasted_coffee_lots'
        ordering = ['-created_at']
        verbose_name = 'Lô Rang'
        verbose_name_plural = 'Lô Rang'

    def __str__(self):
        return f"{self.code} — {self.product.name}"

    def save(self, *args, **kwargs):
        if not self.code:
            ds = timezone.localdate().strftime('%Y%m%d')
            n = RoastedCoffeeLot.objects.filter(
                code__startswith=f'RL-{ds}').count() + 1
            self.code = f"RL-{ds}-{n:03d}"
        super().save(*args, **kwargs)

    @property
    def packaged_kg(self):
        return float(self.total_kg) - float(self.remaining_kg)


class RoastedLotSource(models.Model):
    """Links a RoastedCoffeeLot to source RoastBatch(es)."""

    roasted_lot = models.ForeignKey(
        RoastedCoffeeLot, on_delete=models.CASCADE,
        related_name='sources',
        verbose_name='Lô rang')
    batch = models.ForeignKey(
        RoastBatch, on_delete=models.PROTECT,
        related_name='roasted_usages',
        verbose_name='Mẻ rang nguồn')
    kg_used = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Kg sử dụng')
    percentage = models.DecimalField(
        max_digits=5, decimal_places=1,
        default=100,
        verbose_name='Tỷ lệ (%)')

    class Meta:
        db_table = 'roasted_lot_sources'
        unique_together = ('roasted_lot', 'batch')
        verbose_name = 'Nguồn Mẻ Rang'
        verbose_name_plural = 'Nguồn Mẻ Rang'

    def __str__(self):
        return (f"{self.roasted_lot.code} ← "
                f"{self.batch.batch_code}: {self.percentage}%")


class PackagedProductStock(models.Model):
    """Packaged bags ready for shipment — tracks available quantity."""

    BAG_CHOICES = ProductVariant.BAG_CHOICES
    BAG_WEIGHTS = ProductVariant.BAG_WEIGHTS

    roasted_lot = models.ForeignKey(
        RoastedCoffeeLot, on_delete=models.PROTECT,
        related_name='packaged_stocks',
        verbose_name='Lô rang')
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT,
        related_name='packaged_stocks',
        verbose_name='Sản phẩm')
    variant = models.ForeignKey(
        ProductVariant, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='packaged_stocks',
        verbose_name='Biến thể (SKU)')
    bag_type = models.CharField(
        max_length=10, choices=ProductVariant.BAG_CHOICES,
        verbose_name='Loại túi')
    quantity_total = models.IntegerField(
        verbose_name='Tổng túi đã đóng')
    quantity_available = models.IntegerField(
        verbose_name='Túi còn trong kho')
    total_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Tổng kg')
    packed_date = models.DateField(
        verbose_name='Ngày đóng gói')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Người đóng gói')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'packaged_product_stock'
        ordering = ['-packed_date', '-created_at']
        verbose_name = 'Kho Đóng Gói'
        verbose_name_plural = 'Kho Đóng Gói'

    def __str__(self):
        return (f"{self.product.name} "
                f"{self.quantity_available}/{self.quantity_total}x "
                f"{self.get_bag_type_display()}")

    def save(self, *args, **kwargs):
        w = self.BAG_WEIGHTS.get(self.bag_type, 0)
        self.total_kg = round(w * self.quantity_total, 2)
        super().save(*args, **kwargs)


# ── Deletion Audit Log ──────────────────────────

class DeletionLog(models.Model):
    """Audit trail for deleted records."""

    ACTION_CHOICES = [
        ('DELETE', 'Xoá'),
    ]

    action = models.CharField(
        max_length=20, choices=ACTION_CHOICES,
        default='DELETE', verbose_name='Hành động')
    model_name = models.CharField(
        max_length=50, verbose_name='Loại đối tượng')
    record_code = models.CharField(
        max_length=50, verbose_name='Mã đối tượng')
    detail = models.TextField(
        verbose_name='Chi tiết (JSON)')
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Người xoá')
    deleted_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Thời gian xoá')

    class Meta:
        db_table = 'deletion_logs'
        ordering = ['-deleted_at']
        verbose_name = 'Nhật Ký Xoá'
        verbose_name_plural = 'Nhật Ký Xoá'

    def __str__(self):
        return (f"{self.action} {self.model_name} "
                f"{self.record_code} "
                f"bởi {self.deleted_by}")


# ── Internal Sales (Xuất Bán Hàng Nội Bộ) ──────

class InternalCustomer(models.Model):
    """Internal customer / store location."""

    REGION_CHOICES = [
        ('HCM', 'Hồ Chí Minh'),
        ('HN', 'Hà Nội'),
        ('DN', 'Đà Nẵng'),
        ('OTHER', 'Khác'),
    ]

    code = models.CharField(
        max_length=10, unique=True,
        editable=False, verbose_name='Mã khách hàng')
    name = models.CharField(
        max_length=200, verbose_name='Tên kho/cửa hàng')
    region = models.CharField(
        max_length=10, choices=REGION_CHOICES,
        default='HCM', verbose_name='Khu vực')
    is_active = models.BooleanField(
        default=True, verbose_name='Đang hoạt động')

    class Meta:
        db_table = 'internal_customers'
        ordering = ['name']
        verbose_name = 'Khách Hàng Nội Bộ'
        verbose_name_plural = 'Khách Hàng Nội Bộ'

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.code:
            n = InternalCustomer.objects.count() + 1
            self.code = f"KH-{n:03d}"
        super().save(*args, **kwargs)


class SalesOrder(models.Model):
    """Internal sales order / PO."""

    order_code = models.CharField(
        max_length=20, unique=True,
        editable=False, verbose_name='Mã đơn hàng')
    customer = models.ForeignKey(
        InternalCustomer, on_delete=models.PROTECT,
        related_name='orders',
        verbose_name='Khách hàng')
    order_date = models.DateField(
        verbose_name='Ngày đặt')
    note = models.TextField(
        blank=True, default='',
        verbose_name='Ghi chú')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Người tạo')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'sales_orders'
        ordering = ['-order_date', '-created_at']
        verbose_name = 'Đơn Hàng Nội Bộ'
        verbose_name_plural = 'Đơn Hàng Nội Bộ'

    def __str__(self):
        return f"{self.order_code} → {self.customer.name}"

    def save(self, *args, **kwargs):
        if not self.order_code:
            ds = timezone.localdate().strftime('%Y%m%d')
            n = SalesOrder.objects.filter(
                order_code__startswith=f'SO-{ds}').count() + 1
            self.order_code = f"SO-{ds}-{n:03d}"
        super().save(*args, **kwargs)

    @property
    def total_kg(self):
        return sum(
            float(i.total_kg) for i in self.items.all())

    @property
    def total_items(self):
        return sum(i.quantity for i in self.items.all())


class SalesOrderItem(models.Model):
    """Line item in a sales order."""

    BAG_CHOICES = ProductVariant.BAG_CHOICES
    BAG_WEIGHTS = ProductVariant.BAG_WEIGHTS

    order = models.ForeignKey(
        SalesOrder, on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Đơn hàng')
    packaged_stock = models.ForeignKey(
        PackagedProductStock, on_delete=models.PROTECT,
        null=True, blank=True,
        related_name='sales_items',
        verbose_name='Kho đóng gói')
    # DEPRECATED — kept for data migration, use packaged_stock instead
    finished_product = models.ForeignKey(
        FinishedProduct, on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Thành phẩm (cũ)')
    bag_type = models.CharField(
        max_length=10, choices=ProductVariant.BAG_CHOICES,
        verbose_name='Loại túi')
    quantity = models.IntegerField(
        verbose_name='Số lượng túi')
    total_kg = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='Tổng kg')

    class Meta:
        db_table = 'sales_order_items'
        verbose_name = 'Chi Tiết Đơn Hàng'
        verbose_name_plural = 'Chi Tiết Đơn Hàng'

    def __str__(self):
        name = ''
        if self.packaged_stock:
            name = self.packaged_stock.product.name
        elif self.finished_product:
            name = self.finished_product.name
        return f"{name} {self.quantity}x {self.bag_type}"

    def save(self, *args, **kwargs):
        w = self.BAG_WEIGHTS.get(self.bag_type, 0)
        self.total_kg = round(w * self.quantity, 2)
        super().save(*args, **kwargs)

# ── Inventory Catalog & Goods Receipt ───────────

class InventoryItem(models.Model):
    """Master catalog of all inventory items (from Excel)."""

    item_code = models.CharField(
        max_length=50, unique=True, verbose_name='Mã hàng')
    name = models.CharField(max_length=300, verbose_name='Tên hàng')
    unit_code = models.CharField(
        max_length=20, blank=True, default='', verbose_name='Mã ĐVT')
    unit_name = models.CharField(
        max_length=50, blank=True, default='', verbose_name='ĐVT')
    category_code = models.CharField(
        max_length=20, blank=True, default='', verbose_name='Mã nhóm')
    category_name = models.CharField(
        max_length=100, blank=True, default='', verbose_name='Phân loại')
    is_active = models.BooleanField(default=True, verbose_name='Đang hoạt động')
    current_stock = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        verbose_name='Tồn kho hiện tại')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'inventory_items'
        ordering = ['category_name', 'name']
        verbose_name = 'Hàng Hoá'
        verbose_name_plural = 'Danh Mục Hàng Hoá'

    def __str__(self):
        return f"{self.name} ({self.unit_name})"


class GoodsReceipt(models.Model):
    """A goods receipt / purchase order."""

    receipt_code = models.CharField(
        max_length=20, unique=True, editable=False,
        verbose_name='Mã phiếu nhập')
    receipt_date = models.DateField(verbose_name='Ngày nhập')
    supplier = models.CharField(
        max_length=200, blank=True, default='',
        verbose_name='Nhà cung cấp')
    note = models.TextField(blank=True, default='', verbose_name='Ghi chú')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, verbose_name='Người tạo')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'goods_receipts'
        ordering = ['-receipt_date', '-created_at']
        verbose_name = 'Phiếu Nhập Hàng'
        verbose_name_plural = 'Phiếu Nhập Hàng'

    def __str__(self):
        return f"{self.receipt_code} - {self.receipt_date}"

    def save(self, *args, **kwargs):
        if not self.receipt_code:
            from datetime import date as _date
            rd = self.receipt_date
            if isinstance(rd, str):
                rd = _date.fromisoformat(rd)
                self.receipt_date = rd
            ds = rd.strftime('%Y%m%d')
            n = GoodsReceipt.objects.filter(
                receipt_date=self.receipt_date
            ).count() + 1
            self.receipt_code = f"NH-{ds}-{n:03d}"
        super().save(*args, **kwargs)

    @property
    def total_items(self):
        return self.items.count()

    @property
    def total_value(self):
        return sum(i.quantity * i.unit_price for i in self.items.all())


class GoodsReceiptItem(models.Model):
    """Line item in a goods receipt."""

    receipt = models.ForeignKey(
        GoodsReceipt, on_delete=models.CASCADE,
        related_name='items', verbose_name='Phiếu nhập')
    item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT,
        verbose_name='Hàng hoá')
    quantity = models.DecimalField(
        max_digits=10, decimal_places=2, verbose_name='Số lượng')
    unit_price = models.DecimalField(
        max_digits=12, decimal_places=0, default=0,
        verbose_name='Đơn giá')

    class Meta:
        db_table = 'goods_receipt_items'
        verbose_name = 'Chi Tiết Nhập Hàng'
        verbose_name_plural = 'Chi Tiết Nhập Hàng'

    def __str__(self):
        return f"{self.item.name} x {self.quantity}"

    @property
    def subtotal(self):
        return self.quantity * self.unit_price


class StockMovement(models.Model):
    """Unified inventory ledger — tracks ALL stock movements."""

    TYPE_CHOICES = [
        ('PURCHASE', 'Nhập hàng'),
        ('PRODUCTION_OUT', 'SX tiêu thụ'),
        ('PRODUCTION_IN', 'SX sản xuất'),
        ('BLEND_MOVE', 'Chuyển blend'),
        ('PACKAGING_OUT', 'Xuất đóng gói'),
        ('PACKAGING_IN', 'Nhập đóng gói'),
        ('INTERNAL_SALE', 'Xuất nội bộ'),
        ('ADJUSTMENT', 'Điều chỉnh'),
        ('OPENING', 'Tồn đầu kỳ'),
    ]

    item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT,
        related_name='movements', verbose_name='Hàng hoá')
    movement_date = models.DateField(verbose_name='Ngày')
    movement_type = models.CharField(
        max_length=20, choices=TYPE_CHOICES, verbose_name='Loại')
    quantity = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name='Số lượng',
        help_text='Dương = nhập, Âm = xuất')
    reference_code = models.CharField(
        max_length=100, blank=True, default='',
        verbose_name='Mã tham chiếu')
    note = models.TextField(blank=True, default='', verbose_name='Ghi chú')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'stock_movements'
        ordering = ['-movement_date', '-created_at']
        verbose_name = 'Biến Động Kho'
        verbose_name_plural = 'Biến Động Kho'

    def __str__(self):
        sign = '+' if self.quantity >= 0 else ''
        return f"[{self.movement_type}] {self.item.name}: {sign}{self.quantity}"



# ── Store Orders (Đơn Sản Xuất) ─────────────────

class StoreOrder(models.Model):
    """Purchase order received from a store (parsed from PDF)."""

    STATUS_CHOICES = [
        ('pending', '🟡 Chờ xử lý'),
        ('confirmed', '🔵 Đã xác nhận'),
        ('in_production', '🟠 Đang sản xuất'),
        ('shipped', '🟢 Đã xuất hàng'),
    ]

    po_code = models.CharField(
        max_length=50, unique=True,
        verbose_name='Mã PO')
    store_name = models.CharField(
        max_length=300, verbose_name='Tên cửa hàng')
    store_code = models.CharField(
        max_length=50, blank=True, default='',
        verbose_name='Mã kho')
    store_phone = models.CharField(
        max_length=20, blank=True, default='',
        verbose_name='SĐT')
    store_address = models.TextField(
        blank=True, default='',
        verbose_name='Địa chỉ')
    order_date = models.DateField(
        verbose_name='Ngày tạo đơn')
    expected_date = models.DateField(
        null=True, blank=True,
        verbose_name='Ngày muốn nhận')
    reference_code = models.CharField(
        max_length=50, blank=True, default='',
        verbose_name='Mã tham chiếu')
    note = models.TextField(
        blank=True, default='',
        verbose_name='Ghi chú')
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES,
        default='pending', verbose_name='Trạng thái')
    pdf_file = models.FileField(
        upload_to='store_orders/', blank=True, null=True,
        verbose_name='File PDF gốc')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Người upload')
    confirmed_at = models.DateTimeField(
        null=True, blank=True,
        verbose_name='Thời gian xác nhận')
    shipped_at = models.DateTimeField(
        null=True, blank=True,
        verbose_name='Thời gian xuất')
    sales_order = models.ForeignKey(
        SalesOrder, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='store_orders',
        verbose_name='Đơn xuất liên kết')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'store_orders'
        ordering = ['-order_date', '-created_at']
        verbose_name = 'Đơn Đặt Hàng'
        verbose_name_plural = 'Đơn Đặt Hàng'

    def __str__(self):
        return f"{self.po_code} → {self.store_name}"

    @property
    def is_locked(self):
        """PO is locked once confirmed — items cannot be edited."""
        return self.status in ('confirmed', 'in_production', 'shipped')

    @property
    def total_items(self):
        return self.items.count()

    @property
    def total_quantity(self):
        return sum(
            float(i.quantity_requested) for i in self.items.all())


class StoreOrderItem(models.Model):
    """Line item in a store purchase order."""

    order = models.ForeignKey(
        StoreOrder, on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Đơn hàng')
    item_code = models.CharField(
        max_length=50, verbose_name='Mã hàng')
    item_name = models.CharField(
        max_length=300, verbose_name='Tên hàng')
    unit = models.CharField(
        max_length=20, default='',
        verbose_name='ĐVT')
    quantity_requested = models.DecimalField(
        max_digits=10, decimal_places=2,
        verbose_name='SL yêu cầu')
    quantity_shipped = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        verbose_name='SL đã xuất')
    matched_variant = models.ForeignKey(
        ProductVariant, on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='SP đã nhận diện')
    note = models.TextField(
        blank=True, default='',
        verbose_name='Ghi chú')

    class Meta:
        db_table = 'store_order_items'
        verbose_name = 'Chi Tiết Đơn Hàng'
        verbose_name_plural = 'Chi Tiết Đơn Hàng'

    def save(self, *args, **kwargs):
        # Allow quantity_shipped updates on locked orders
        if self.pk and self.order.is_locked:
            if not kwargs.get('update_fields'):
                raise ValueError(
                    f"Đơn hàng {self.order.po_code} đã khoá. "
                    f"Không thể sửa chi tiết.")
            allowed = {'quantity_shipped', 'matched_variant', 'note'}
            changes = set(kwargs['update_fields'])
            forbidden = changes - allowed
            if forbidden:
                raise ValueError(
                    f"Đơn hàng đã khoá — không thể sửa: "
                    f"{', '.join(forbidden)}")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.item_name} x {self.quantity_requested}"


class ProductMapping(models.Model):
    """Maps SCM item codes (from store PO PDFs)
    to Products in the catalog.
    Once mapped, orders auto-suggest the right product."""

    scm_item_code = models.CharField(
        max_length=50, unique=True,
        verbose_name='Mã hàng SCM')
    scm_item_name = models.CharField(
        max_length=300, blank=True, default='',
        verbose_name='Tên hàng SCM')
    product = models.ForeignKey(
        Product, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='scm_mappings',
        verbose_name='Sản phẩm tương ứng')
    # DEPRECATED — kept for data migration
    finished_product = models.ForeignKey(
        FinishedProduct, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='scm_mappings_legacy',
        verbose_name='Thành phẩm (cũ)')
    bag_type = models.CharField(
        max_length=10, choices=ProductVariant.BAG_CHOICES,
        blank=True, default='',
        verbose_name='Loại túi')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'product_mappings'
        verbose_name = 'Mapping SP'
        verbose_name_plural = 'Mapping SP'

    def __str__(self):
        p = self.product.name if self.product else '(chưa map)'
        return f"{self.scm_item_code} → {p}"

class SyncLog(models.Model):
    """Audit trail for Google Sheets sync operations."""

    ACTION_CHOICES = [
        ('CREATE', 'Tạo mới'),
        ('UPDATE', 'Cập nhật'),
        ('DELETE', 'Xoá'),
    ]
    STATUS_CHOICES = [
        ('SUCCESS', 'Thành công'),
        ('FAILED', 'Thất bại'),
        ('PENDING', 'Đang chờ'),
    ]

    model_name = models.CharField(max_length=100, verbose_name='Model')
    record_id = models.IntegerField(verbose_name='Record ID')
    action = models.CharField(
        max_length=10, choices=ACTION_CHOICES, verbose_name='Hành động')
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES,
        default='PENDING', verbose_name='Trạng thái')
    sheet_name = models.CharField(
        max_length=100, blank=True, default='', verbose_name='Sheet')
    error_message = models.TextField(
        blank=True, default='', verbose_name='Lỗi')
    synced_at = models.DateTimeField(
        auto_now_add=True, verbose_name='Thời gian sync')

    class Meta:
        db_table = 'sync_logs'
        ordering = ['-synced_at']
        verbose_name = 'Sync Log'
        verbose_name_plural = 'Sync Logs'

    def __str__(self):
        return f"[{self.action}] {self.model_name}#{self.record_id} → {self.status}"
