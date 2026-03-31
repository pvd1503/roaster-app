from django.contrib import admin
from .models import InventoryOpening, DailyRoastBatch, ImportLog


@admin.register(InventoryOpening)
class InventoryOpeningAdmin(admin.ModelAdmin):
    list_display = ['date', 'product_name', 'product_type', 'quantity_kg', 'source_file']
    list_filter = ['date', 'product_type']
    search_fields = ['product_name']


@admin.register(DailyRoastBatch)
class DailyRoastBatchAdmin(admin.ModelAdmin):
    list_display = ['roast_date', 'roaster', 'green_coffee_name', 'input_weight_kg', 'output_weight_kg', 'yield_percent']
    list_filter = ['roast_date', 'roaster']


@admin.register(ImportLog)
class ImportLogAdmin(admin.ModelAdmin):
    list_display = ['date', 'folder_name', 'file_name', 'status', 'green_count', 'roasted_count']
    list_filter = ['status']
