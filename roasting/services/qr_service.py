"""
QR Code Service
Generates QR codes for roast batches containing traceability data.
"""
import json
import os
import qrcode
from django.conf import settings


def generate_qr_code(batch):
    """
    Generate a QR code for a roast batch.
    
    The QR contains JSON data with batch traceability information.
    Saves the QR image to media/qrcodes/<batch_code>.png
    
    Args:
        batch: RoastBatch instance
    
    Returns:
        str: relative path to the generated QR code image
    """
    # Build QR payload
    payload = {
        'batch_code': batch.batch_code,
        'roast_date': str(batch.roast_date),
        'profile_name': batch.profile_name,
        'roaster': batch.roaster.get_full_name() or batch.roaster.username,
        'machine': batch.machine.name,
        'qc_score': batch.qc_score,
        'trace_url': f'/trace/{batch.batch_code}/',
    }
    
    # Generate QR code
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(json.dumps(payload, ensure_ascii=False))
    qr.make(fit=True)
    
    img = qr.make_image(fill_color='black', back_color='white')
    
    # Save to media/qrcodes/
    qr_dir = os.path.join(settings.MEDIA_ROOT, 'qrcodes')
    os.makedirs(qr_dir, exist_ok=True)
    
    filename = f"{batch.batch_code}.png"
    filepath = os.path.join(qr_dir, filename)
    img.save(filepath)
    
    # Return relative path
    relative_path = f"qrcodes/{filename}"
    
    # Update batch
    batch.qr_code_path = relative_path
    batch.save(update_fields=['qr_code_path'])
    
    return relative_path
