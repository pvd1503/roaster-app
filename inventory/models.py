from django.db import models
from django.conf import settings
from decimal import Decimal


class InventoryOpening(models.Model):
    """Daily opening inventory imported from Excel.
    Each row = one product (Green or Roasted) with its quantity for a given date.
    """
    
    PRODUCT_TYPE_CHOICES = [
        ('GREEN', 'Nhân Xanh (Green Bean)'),
        ('ROASTED', 'Đã Rang (Roasted)'),
    ]
    
    date = models.DateField(verbose_name='Ngày')
    product_name = models.CharField(max_length=300, verbose_name='Tên sản phẩm')
    product_type = models.CharField(max_length=10, choices=PRODUCT_TYPE_CHOICES, verbose_name='Loại')
    quantity_kg = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Số lượng (kg)')
    source_file = models.CharField(max_length=500, verbose_name='File nguồn')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'inventory_opening'
        ordering = ['date', 'product_type', 'product_name']
        verbose_name = 'Tồn Kho Đầu Ngày'
        verbose_name_plural = 'Tồn Kho Đầu Ngày'
        constraints = [
            models.UniqueConstraint(
                fields=['date', 'product_name'],
                name='unique_daily_product'
            )
        ]
    
    def __str__(self):
        return f"[{self.date}] {self.product_type}: {self.product_name} = {self.quantity_kg}kg"


class DailyRoastBatch(models.Model):
    """A roast batch created during the day, consuming green coffee from opening inventory.
    Auto-converts Green_* name to Roasted_* for inventory tracking.
    Roasted stock is tracked per batch date for FIFO management.
    """
    
    roast_date = models.DateField(verbose_name='Ngày rang')
    roaster = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='daily_roast_batches', verbose_name='Nhân viên rang'
    )
    green_coffee_name = models.CharField(max_length=300, verbose_name='Nhân xanh sử dụng')
    roasted_product_name = models.CharField(
        max_length=300, verbose_name='Mã sản phẩm đã rang',
        blank=True, default='',
        help_text='Auto-generated: Green_X → Roasted_X'
    )
    inventory_item = models.ForeignKey(
        InventoryOpening, on_delete=models.PROTECT,
        related_name='roast_batches', verbose_name='Mục tồn kho',
        null=True, blank=True
    )
    input_weight_kg = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Khối lượng đầu vào (kg)')
    output_weight_kg = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Khối lượng đầu ra (kg)')
    yield_percent = models.DecimalField(max_digits=5, decimal_places=2, editable=False, default=0, verbose_name='Yield (%)')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'daily_roast_batches'
        ordering = ['-roast_date', '-created_at']
        verbose_name = 'Mẻ Rang Ngày'
        verbose_name_plural = 'Mẻ Rang Ngày'
    
    def __str__(self):
        return f"[{self.roast_date}] {self.roasted_product_name}: {self.input_weight_kg}kg → {self.output_weight_kg}kg"
    
    @staticmethod
    def convert_green_to_roasted(green_name):
        """Convert Green_X product name to Roasted_X."""
        if green_name.startswith('Green_'):
            return 'Roasted_' + green_name[6:]  # len('Green_') == 6
        return 'Roasted_' + green_name
    
    def save(self, *args, **kwargs):
        # Auto-generate roasted product name
        if not self.roasted_product_name and self.green_coffee_name:
            self.roasted_product_name = self.convert_green_to_roasted(self.green_coffee_name)
        # Auto-calculate yield
        if self.input_weight_kg and self.input_weight_kg > 0:
            self.yield_percent = (self.output_weight_kg / self.input_weight_kg) * 100
        super().save(*args, **kwargs)


class ImportLog(models.Model):
    """Tracks Excel import history to prevent duplicates."""
    
    STATUS_CHOICES = [
        ('SUCCESS', 'Thành công'),
        ('ERROR', 'Lỗi'),
    ]
    
    date = models.DateField(unique=True, verbose_name='Ngày import')
    folder_name = models.CharField(max_length=100, verbose_name='Tên thư mục')
    file_name = models.CharField(max_length=300, verbose_name='Tên file')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, verbose_name='Trạng thái')
    green_count = models.IntegerField(default=0, verbose_name='Số mục Green')
    roasted_count = models.IntegerField(default=0, verbose_name='Số mục Roasted')
    total_green_kg = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='Tổng Green (kg)')
    total_roasted_kg = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='Tổng Roasted (kg)')
    error_message = models.TextField(blank=True, default='', verbose_name='Lỗi')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'import_logs'
        ordering = ['-date']
        verbose_name = 'Lịch Sử Import'
        verbose_name_plural = 'Lịch Sử Import'
    
    def __str__(self):
        return f"Import {self.folder_name} → {self.status}"
