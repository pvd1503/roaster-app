"""
Django Signals for auto-syncing model changes to Google Sheets.
Runs sync in a background thread to avoid blocking HTTP requests.
"""
import logging
import threading
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver

from roasting.services.sync_config import get_sheet_name_for_model, SHEET_CONFIG

logger = logging.getLogger('gsheet_sync')

# Models to watch — import lazily to avoid circular imports
WATCHED_MODELS = [
    'roasting.GreenBeanLot',
    'roasting.RoastBatch',
    'roasting.FinishedProduct',
    'roasting.ProductionCost',
    'roasting.InventoryLedger',
    'roasting.PackagingRecord',
    'roasting.Machine',
    'roasting.MaintenanceLog',
    'roasting.SalesOrder',
    'roasting.SalesOrderItem',
]

# Skip sync for these models to avoid infinite loops
SKIP_MODELS = {'roasting.SyncLog'}


def _do_sync(instance, action, model_name):
    """Background worker: append record to Google Sheets + log result."""
    try:
        from roasting.services.gsheet_service import GoogleSheetSync
        from roasting.models import SyncLog

        sheet_name = get_sheet_name_for_model(type(instance))
        if not sheet_name:
            return

        sync = GoogleSheetSync.get_instance()
        result = sync.append_record(sheet_name, instance, action=action)

        # Also sync SalesOrder items when the parent order is saved
        if model_name == 'roasting.SalesOrder' and action != 'DELETE':
            for item in instance.items.all():
                sync.append_record('sales_orders', item, action=action)

        # Log the sync result
        SyncLog.objects.create(
            model_name=model_name,
            record_id=getattr(instance, 'id', 0) or 0,
            action=action,
            sheet_name=sheet_name,
            status='SUCCESS' if result is True else 'FAILED',
            error_message='' if result is True else str(result),
        )

    except Exception as e:
        logger.error(f'Sync thread error: {e}')
        try:
            from roasting.models import SyncLog
            SyncLog.objects.create(
                model_name=model_name,
                record_id=getattr(instance, 'id', 0) or 0,
                action=action,
                status='FAILED',
                error_message=str(e),
            )
        except Exception:
            pass


def sync_to_sheet_async(instance, action, model_name):
    """Fire-and-forget: launch sync in a daemon thread."""
    thread = threading.Thread(
        target=_do_sync,
        args=(instance, action, model_name),
        daemon=True,
    )
    thread.start()


def on_model_save(sender, instance, created, **kwargs):
    """post_save handler — sync CREATE or UPDATE to Google Sheets."""
    model_name = f"{sender._meta.app_label}.{sender.__name__}"
    if model_name in SKIP_MODELS:
        return
    action = 'CREATE' if created else 'UPDATE'
    sync_to_sheet_async(instance, action, model_name)


def on_model_delete(sender, instance, **kwargs):
    """post_delete handler — sync DELETE to Google Sheets."""
    model_name = f"{sender._meta.app_label}.{sender.__name__}"
    if model_name in SKIP_MODELS:
        return
    sync_to_sheet_async(instance, 'DELETE', model_name)


def register_signals():
    """Connect signals for all watched models."""
    from roasting.services.sync_config import get_model_class

    for model_path in WATCHED_MODELS:
        try:
            model_class = get_model_class(model_path)
            post_save.connect(
                on_model_save, sender=model_class,
                dispatch_uid=f'gsheet_save_{model_path}'
            )
            post_delete.connect(
                on_model_delete, sender=model_class,
                dispatch_uid=f'gsheet_delete_{model_path}'
            )
            logger.debug(f'Registered sync signals for {model_path}')
        except Exception as e:
            logger.warning(f'Could not register signals for {model_path}: {e}')
