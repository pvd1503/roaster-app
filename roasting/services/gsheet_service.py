"""
Google Sheets Sync Service
Handles authentication, connection, and append-only data sync to Google Sheets.
"""
import os
import uuid
import logging
import gspread
from datetime import datetime
from dotenv import load_dotenv
from google.oauth2.service_account import Credentials

# Load .env file
load_dotenv()

from .sync_config import (
    SHEET_CONFIG, get_header_row, resolve_field,
    get_model_class, get_sheet_name_for_model,
)

logger = logging.getLogger('gsheet_sync')

# Google API scopes
SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive',
]


class GoogleSheetSync:
    """Manages connection and sync operations to Google Sheets."""

    _instance = None
    _client = None
    _spreadsheet = None
    _worksheets = {}

    @classmethod
    def get_instance(cls):
        """Singleton — reuse connection across requests."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        self._connect()

    def _connect(self):
        """Authenticate and open the spreadsheet."""
        try:
            creds_path = os.environ.get(
                'GSHEET_CREDENTIALS_PATH',
                'credentials/gsheet_service_account.json'
            )
            spreadsheet_id = os.environ.get('GSHEET_SPREADSHEET_ID', '')

            if not spreadsheet_id:
                logger.warning('GSHEET_SPREADSHEET_ID not set, sync disabled.')
                return

            # Resolve relative path from project root
            if not os.path.isabs(creds_path):
                from django.conf import settings
                creds_path = os.path.join(settings.BASE_DIR, creds_path)

            creds = Credentials.from_service_account_file(creds_path, scopes=SCOPES)
            self._client = gspread.authorize(creds)
            self._spreadsheet = self._client.open_by_key(spreadsheet_id)
            self._worksheets = {}
            logger.info(f'Connected to spreadsheet: {self._spreadsheet.title}')
        except Exception as e:
            logger.error(f'Failed to connect to Google Sheets: {e}')
            self._client = None
            self._spreadsheet = None

    def _get_worksheet(self, sheet_name):
        """Get or create a worksheet by name, with header row."""
        if not self._spreadsheet:
            return None

        if sheet_name in self._worksheets:
            return self._worksheets[sheet_name]

        try:
            ws = self._spreadsheet.worksheet(sheet_name)
        except gspread.WorksheetNotFound:
            # Create new worksheet with headers
            ws = self._spreadsheet.add_worksheet(
                title=sheet_name, rows=1000, cols=30
            )
            headers = get_header_row(sheet_name)
            if headers:
                ws.update('A1', [headers])
            logger.info(f'Created new worksheet: {sheet_name}')

        self._worksheets[sheet_name] = ws
        return ws

    def append_record(self, sheet_name, instance, action='CREATE'):
        """
        Append a single record to the specified sheet.
        Returns True on success, error message on failure.
        """
        if not self._spreadsheet:
            return 'Spreadsheet not connected'

        try:
            config = SHEET_CONFIG.get(sheet_name)
            if not config:
                return f'No config for sheet: {sheet_name}'

            ws = self._get_worksheet(sheet_name)
            if not ws:
                return 'Could not get worksheet'

            # Build the row
            sync_id = str(uuid.uuid4())[:8]
            synced_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            record_id = getattr(instance, 'id', 0) or 0

            row = [sync_id, synced_at, action, record_id]
            for field_spec in config['fields']:
                val = resolve_field(instance, field_spec)
                # Convert to string-safe values
                if hasattr(val, 'isoformat'):
                    val = val.strftime('%Y-%m-%d %H:%M:%S') if hasattr(val, 'hour') else str(val)
                elif isinstance(val, (int, float)):
                    val = float(val)
                else:
                    val = str(val) if val else ''
                row.append(val)

            ws.append_row(row, value_input_option='USER_ENTERED')
            return True

        except Exception as e:
            error_msg = str(e)
            logger.error(f'Sync error [{sheet_name}]: {error_msg}')
            # Reset connection on auth errors
            if 'invalid_grant' in error_msg or '401' in error_msg:
                self._instance = None
            return error_msg

    def sync_full(self, sheet_name):
        """
        Full sync: append ALL records from a model to the sheet.
        Used for initial data load.
        """
        config = SHEET_CONFIG.get(sheet_name)
        if not config or not config.get('model'):
            return f'No model for sheet: {sheet_name}'

        model_class = get_model_class(config['model'])
        queryset = model_class.objects.all()

        success_count = 0
        error_count = 0

        for instance in queryset:
            result = self.append_record(sheet_name, instance, action='CREATE')
            if result is True:
                success_count += 1
            else:
                error_count += 1

        return {
            'sheet': sheet_name,
            'total': queryset.count(),
            'success': success_count,
            'errors': error_count,
        }

    def sync_all_full(self):
        """Full sync all sheets."""
        results = {}
        for sheet_name, config in SHEET_CONFIG.items():
            if config.get('model'):
                results[sheet_name] = self.sync_full(sheet_name)
        return results
