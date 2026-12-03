from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0004_venuephoto'),
    ]

    operations = [
        migrations.AddField(
            model_name='venue',
            name='phone',
            field=models.CharField(blank=True, default='', help_text='Контактный телефон, +996XXXXXXXXX', max_length=20),
        ),
    ]
