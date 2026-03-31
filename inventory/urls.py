from django.urls import path
from . import views

urlpatterns = [
    # Unified inventory (merged Tồn Kho + Tồn Kho Ngày)
    path('', views.unified_inventory_view, name='inventory_dashboard'),
    
    # Daily roast
    path('daily-roast/create/', views.daily_roast_form_view, name='daily_roast_create'),
    path('daily-roast/', views.daily_roast_list_view, name='daily_roast_list'),
    
    # API
    path('api/daily-summary/', views.daily_summary_api, name='api_daily_summary'),
    path('api/green-stock/', views.green_stock_api, name='api_green_stock'),
]
