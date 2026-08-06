from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('predictions', '0035_marketcalibrationrun'),
    ]

    operations = [
        migrations.AddField(
            model_name='importjob',
            name='params',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
