"""
Sync Configuration — Maps Django models to Google Sheets columns.
Each entry defines: sheet_name → (model_path, field_list, fk_resolvers)
"""

# Each field is either:
# - str: direct field name on the model
# - tuple(display_name, accessor_string): for FK or computed fields
#   accessor_string uses '.' for FK traversal, e.g. 'roaster.username'

SHEET_CONFIG = {
    'green_bean_lots': {
        'model': 'roasting.GreenBeanLot',
        'fields': [
            'lot_code', 'origin', 'supplier',
            'import_date', 'quantity_kg', 'remaining_quantity_kg',
            'price_per_kg', 'created_at',
        ],
    },
    'roast_batches': {
        'model': 'roasting.RoastBatch',
        'fields': [
            'batch_code', 'roast_date',
            ('roaster_name', 'roaster.username'),
            ('machine_name', 'machine.name'),
            'green_bean_name', 'input_weight_kg',
            'roasted_output_kg', 'loss_percent',
            'roast_duration', 'status', 'created_at',
        ],
    },
    'finished_products': {
        'model': 'roasting.FinishedProduct',
        'fields': [
            'code', 'name', 'product_type',
            'total_weight_kg', 'remaining_weight_kg',
            'created_at',
        ],
    },
    'sales_orders': {
        'model': 'roasting.SalesOrderItem',
        'flatten_parent': 'order',
        'fields': [
            ('order_code', 'order.order_code'),
            ('order_date', 'order.order_date'),
            ('customer_name', 'order.customer.name'),
            ('customer_region', 'order.customer.region'),
            ('product_name', 'finished_product.name'),
            'bag_type', 'quantity', 'total_kg',
            ('note', 'order.note'),
            ('created_by', 'order.created_by.username'),
        ],
    },
    'production_costs': {
        'model': 'roasting.ProductionCost',
        'fields': [
            'date', 'packaging_cost', 'electricity_cost',
            'tool_cost', 'bonus_cost', 'other_cost',
            ('total', 'total'),
            ('related_batch_code', 'related_batch.batch_code'),
        ],
    },
    'inventory_ledger': {
        'model': 'roasting.InventoryLedger',
        'fields': [
            'type', 'product_name', 'quantity_kg',
            'note', 'created_at',
        ],
    },
    'packaging_records': {
        'model': 'roasting.PackagingRecord',
        'fields': [
            'packed_date',
            ('product_name', 'finished_product.name'),
            'bag_type', 'quantity',
            ('packed_by', 'packed_by.username'),
            'created_at',
        ],
    },
    'machines': {
        'model': 'roasting.Machine',
        'fields': [
            'name', 'max_capacity_per_day_kg',
            'batch_size_kg', 'status',
        ],
    },
    'maintenance_logs': {
        'model': 'roasting.MaintenanceLog',
        'fields': [
            'log_date',
            ('machine_name', 'machine.name'),
            'log_type', 'description', 'cost',
            ('created_by', 'created_by.username'),
        ],
    },
    'daily_summary': {
        'model': None,  # Computed, not from a single model
        'fields': [
            'date', 'green_bean_imported_kg', 'roasted_kg',
            'exported_kg', 'total_batches', 'avg_yield_percent',
            'total_production_cost', 'total_green_bean_cost',
            'bonus_cost',
        ],
    },
}


def get_header_row(sheet_name):
    """Get the header row for a given sheet, including sync metadata columns."""
    config = SHEET_CONFIG.get(sheet_name)
    if not config:
        return []
    headers = ['sync_id', 'synced_at', 'action', 'record_id']
    for f in config['fields']:
        if isinstance(f, tuple):
            headers.append(f[0])
        else:
            headers.append(f)
    return headers


def resolve_field(instance, field_spec):
    """Resolve a field value from a model instance.
    Supports dotted FK traversal like 'roaster.username'.
    """
    if isinstance(field_spec, tuple):
        accessor = field_spec[1]
    else:
        accessor = field_spec

    obj = instance
    for part in accessor.split('.'):
        if obj is None:
            return ''
        try:
            obj = getattr(obj, part)
            # If it's a callable (like a property), call it
            if callable(obj) and not hasattr(obj, '__self__'):
                obj = obj()
        except (AttributeError, Exception):
            return ''
    return obj if obj is not None else ''


def get_model_class(model_path):
    """Import and return the model class from a dotted path like 'roasting.GreenBeanLot'."""
    from django.apps import apps
    app_label, model_name = model_path.split('.')
    return apps.get_model(app_label, model_name)


def get_sheet_name_for_model(model_class):
    """Find the sheet name for a given model class."""
    model_path = f"{model_class._meta.app_label}.{model_class.__name__}"
    for sheet_name, config in SHEET_CONFIG.items():
        if config.get('model') == model_path:
            return sheet_name
    return None
