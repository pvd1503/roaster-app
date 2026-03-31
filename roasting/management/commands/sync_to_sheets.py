"""
Management command: sync_to_sheets
Full-sync all data or retry failed syncs.

Usage:
    python manage.py sync_to_sheets --full          # Full sync everything
    python manage.py sync_to_sheets --full --sheet green_bean_lots  # One sheet
    python manage.py sync_to_sheets --retry          # Retry failed syncs
    python manage.py sync_to_sheets --dry-run        # Preview only
"""
from django.core.management.base import BaseCommand
from roasting.services.gsheet_service import GoogleSheetSync
from roasting.services.sync_config import SHEET_CONFIG, get_model_class
from roasting.models import SyncLog


class Command(BaseCommand):
    help = 'Sync data to Google Sheets (full sync or retry failed)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--full', action='store_true',
            help='Full sync: append all existing records')
        parser.add_argument(
            '--sheet', type=str, default='',
            help='Sync only a specific sheet (name from sync_config)')
        parser.add_argument(
            '--retry', action='store_true',
            help='Retry all FAILED sync log entries')
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Preview what would be synced, without writing')

    def handle(self, *args, **options):
        full = options['full']
        sheet = options['sheet']
        retry = options['retry']
        dry_run = options['dry_run']

        if dry_run:
            self.stdout.write(self.style.WARNING('=== DRY RUN ==='))

        if full:
            self._full_sync(sheet, dry_run)
        elif retry:
            self._retry_failed(dry_run)
        else:
            self.stdout.write('Please specify --full or --retry')

    def _full_sync(self, sheet_filter, dry_run):
        """Full sync: append all records from each model."""
        sync = GoogleSheetSync.get_instance()

        sheets_to_sync = (
            {sheet_filter: SHEET_CONFIG[sheet_filter]}
            if sheet_filter and sheet_filter in SHEET_CONFIG
            else {k: v for k, v in SHEET_CONFIG.items() if v.get('model')}
        )

        for sheet_name, config in sheets_to_sync.items():
            model_path = config.get('model')
            if not model_path:
                continue

            model_class = get_model_class(model_path)
            count = model_class.objects.count()

            self.stdout.write(
                f'\n📋 {sheet_name}: {count} records from {model_path}'
            )

            if dry_run:
                self.stdout.write(self.style.WARNING(f'   → Would append {count} rows'))
                continue

            result = sync.sync_full(sheet_name)
            if isinstance(result, dict):
                self.stdout.write(self.style.SUCCESS(
                    f'   ✅ {result["success"]}/{result["total"]} synced'
                ))
                if result['errors']:
                    self.stdout.write(self.style.ERROR(
                        f'   ❌ {result["errors"]} errors'
                    ))

                # Log to SyncLog
                SyncLog.objects.create(
                    model_name=model_path,
                    record_id=0,
                    action='CREATE',
                    sheet_name=sheet_name,
                    status='SUCCESS' if result['errors'] == 0 else 'FAILED',
                    error_message=f"Full sync: {result['success']}/{result['total']}",
                )
            else:
                self.stdout.write(self.style.ERROR(f'   ❌ {result}'))

        self.stdout.write(self.style.SUCCESS('\n✅ Full sync complete'))

    def _retry_failed(self, dry_run):
        """Retry all FAILED sync log entries."""
        failed = SyncLog.objects.filter(status='FAILED').order_by('synced_at')
        count = failed.count()
        self.stdout.write(f'\n🔄 Found {count} failed sync entries')

        if count == 0:
            return

        if dry_run:
            for entry in failed[:20]:
                self.stdout.write(f'   → Would retry: {entry}')
            return

        sync = GoogleSheetSync.get_instance()
        success = 0
        still_failed = 0

        for entry in failed:
            try:
                model_class = get_model_class(entry.model_name)
                instance = model_class.objects.get(id=entry.record_id)
                result = sync.append_record(
                    entry.sheet_name, instance, action=entry.action
                )
                if result is True:
                    entry.status = 'SUCCESS'
                    entry.error_message = 'Retried successfully'
                    entry.save()
                    success += 1
                else:
                    still_failed += 1
            except Exception as e:
                still_failed += 1
                self.stdout.write(self.style.ERROR(f'   ❌ {entry}: {e}'))

        self.stdout.write(self.style.SUCCESS(
            f'\n✅ Retry complete: {success} fixed, {still_failed} still failed'
        ))
