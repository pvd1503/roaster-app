from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register(r'green-beans', views.GreenBeanLotViewSet, basename='greenbean')
router.register(r'batches', views.RoastBatchViewSet, basename='batch')
router.register(r'machines', views.MachineViewSet, basename='machine')
router.register(r'costs', views.ProductionCostViewSet, basename='cost')
router.register(r'ledger', views.InventoryLedgerViewSet, basename='ledger')

urlpatterns = [
    # REST API
    path('api/', include(router.urls)),
    path('api/roaster-performance/', views.roaster_performance_api, name='api_roaster_performance'),
    path('api/machine-utilization/', views.machine_utilization_api, name='api_machine_utilization'),
    path('api/batch-cost/<int:batch_id>/', views.batch_cost_api, name='api_batch_cost'),
    path('api/dashboard-summary/', views.dashboard_summary_api, name='api_dashboard_summary'),
    
    # Template views
    path('green-beans/', views.green_bean_list_view, name='green_bean_list'),
    path('green-beans/create/', views.green_bean_create_view, name='green_bean_create'),
    path('batches/', views.unified_roast_view, name='batch_list'),
    path('batches/create/', views.roast_batch_create_view, name='batch_create'),
    path('batches/<int:pk>/', views.roast_batch_detail_view, name='batch_detail'),
    path('machines/', views.machine_list_view, name='machine_list'),
    path('machines/create/', views.machine_create_view, name='machine_create'),
    path('costs/', views.cost_list_view, name='cost_list'),
    path('costs/create/', views.cost_create_view, name='cost_create'),
    path('maintenance/create/', views.maintenance_log_create, name='maintenance_create'),
    path('finished-products/', views.finished_product_list_view, name='finished_product_list'),
    path('finished-products/create/', views.finished_product_create_view, name='finished_product_create'),
    path('finished-products/pack/', views.packaging_create_view, name='packaging_create'),

    # 3-Tier Inventory: Roasted Lots + Packaged Stock
    path('roasted-lots/', views.roasted_lot_list_view, name='roasted_lot_list'),
    path('roasted-lots/create/', views.roasted_lot_create_view, name='roasted_lot_create'),
    path('roasted-lots/package/', views.packaging_from_lot_view, name='packaging_from_lot'),
    
    # Delete
    path('batches/<int:pk>/delete/', views.delete_roast_batch_view, name='batch_delete'),
    path('finished-products/<int:pk>/delete/', views.delete_finished_product_view, name='finished_product_delete'),
    
    # QR Trace (public)
    path('trace/<str:batch_code>/', views.trace_view, name='trace'),

    # Internal Sales POS
    path('sales/', views.sales_pos_view, name='sales_pos'),
    path('sales/orders/', views.sales_order_list_view, name='sales_order_list'),
    path('sales/orders/<int:pk>/invoice/', views.sales_invoice_view, name='sales_invoice'),
    path('sales/orders/<int:pk>/delete/', views.sales_order_delete_view, name='sales_order_delete'),

    # Inventory: Goods Receipt + Reconciliation
    path('inventory/import/', views.goods_receipt_create_view, name='goods_receipt_create'),
    path('inventory/imports/', views.goods_receipt_list_view, name='goods_receipt_list'),
    path('inventory/reconciliation/', views.stock_reconciliation_view, name='stock_reconciliation'),
    path('api/inventory-items/', views.inventory_items_api, name='inventory_items_api'),

    # GTIN
    path('finished-products/<int:pk>/gtin/', views.update_gtin_view, name='update_gtin'),

    # Product Catalog
    path('products/', views.product_catalog_view, name='product_catalog'),
    path('products/create/', views.product_create_view, name='product_create'),
    path('products/<int:pk>/edit/', views.product_edit_view, name='product_edit'),
    path('products/<int:pk>/delete/', views.product_delete_view, name='product_delete'),
    path('products/<int:pk>/add-variant/', views.product_add_variant_view, name='product_add_variant'),
    path('products/auto-import/', views.product_auto_import_view, name='product_auto_import'),

    # Recipes (Công Thức Chế Biến)
    path('recipes/', views.recipe_list_view, name='recipe_list'),
    path('recipes/create/', views.recipe_create_view, name='recipe_create'),
    path('recipes/<int:pk>/add-item/', views.recipe_add_item_view, name='recipe_add_item'),
    path('recipes/<int:pk>/delete/', views.recipe_delete_view, name='recipe_delete'),
    path('recipes/<int:pk>/toggle/', views.recipe_toggle_view, name='recipe_toggle'),
    path('recipes/item/<int:pk>/delete/', views.recipe_item_delete_view, name='recipe_item_delete'),
    path('recipes/import/', views.recipe_import_view, name='recipe_import'),

    # Store Orders (Đơn Sản Xuất)
    path('store-orders/', views.store_order_list_view, name='store_order_list'),
    path('store-orders/upload/', views.store_order_upload_view, name='store_order_upload'),
    path('store-orders/<int:pk>/', views.store_order_detail_view, name='store_order_detail'),
    path('store-orders/<int:pk>/plan/', views.production_plan_view, name='store_order_plan'),
    path('store-orders/<int:pk>/ship/', views.store_order_ship_view, name='store_order_ship'),
    path('store-orders/<int:pk>/invoice/', views.store_order_invoice_view, name='store_order_invoice'),
]
