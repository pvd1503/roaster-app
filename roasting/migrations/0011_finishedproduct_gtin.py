# Generated manually

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('roasting', '0010_goodsreceipt_inventoryitem_stockmovement_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='finishedproduct',
            name='gtin',
            field=models.CharField(
                blank=True, default='', help_text='Mã barcode 8-14 số cho xuất bán ngoài',
                max_length=14, verbose_name='Mã GTIN'),
        ),
    ]
