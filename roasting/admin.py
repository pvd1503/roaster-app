from django.contrib import admin
from .models import GreenBeanLot, Machine, RoastBatch, ProductionCost, InventoryLedger, BatchGreenBeanUsage, FinishedProduct

@admin.register(GreenBeanLot)
class GreenBeanLotAdmin(admin.ModelAdmin):
    list_display = ['lot_code', 'origin', 'supplier', 'import_date', 'quantity_kg', 'remaining_quantity_kg', 'price_per_kg']
    list_filter = ['origin', 'supplier']
    search_fields = ['lot_code', 'origin']

@admin.register(Machine)
class MachineAdmin(admin.ModelAdmin):
    list_display = ['name', 'max_capacity_per_day_kg']

@admin.register(RoastBatch)
class RoastBatchAdmin(admin.ModelAdmin):
    list_display = ['batch_code', 'roast_date', 'machine', 'roaster', 'green_bean_used_kg', 'roasted_output_kg', 'loss_percent', 'qc_score']
    list_filter = ['roast_date', 'machine', 'roaster']
    search_fields = ['batch_code']

@admin.register(ProductionCost)
class ProductionCostAdmin(admin.ModelAdmin):
    list_display = ['date', 'packaging_cost', 'electricity_cost', 'tool_cost', 'other_cost', 'related_batch']

@admin.register(InventoryLedger)
class InventoryLedgerAdmin(admin.ModelAdmin):
    list_display = ['type', 'reference_id', 'quantity', 'created_at']
    list_filter = ['type']

@admin.register(BatchGreenBeanUsage)
class BatchGreenBeanUsageAdmin(admin.ModelAdmin):
    list_display = ['batch', 'green_bean_lot', 'quantity_used_kg', 'price_per_kg']

@admin.register(FinishedProduct)
class FinishedProductAdmin(admin.ModelAdmin):
    list_display = ['code', 'name', 'blend_type', 'total_kg', 'gtin', 'created_at']
    search_fields = ['code', 'name', 'gtin']
    list_filter = ['blend_type']
    list_editable = ['gtin']
