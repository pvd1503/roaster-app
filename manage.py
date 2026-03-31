#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys

# ============================================================
# CRITICAL: Patch DNS reverse lookup IMMEDIATELY at import time
# macOS has broken reverse DNS that causes 15-35s delays per request
# Must happen BEFORE any other import touches the socket module
# ============================================================
import socket
socket.getfqdn = lambda name='': name or 'localhost'
_orig_gethostbyaddr = socket.gethostbyaddr
socket.gethostbyaddr = lambda ip: (ip, [], [ip])


def main():
    """Run administrative tasks."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'roaster_project.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
