import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('businesses', '0001_initial'),
        ('inventory', '0003_stockbalance_stockmovement'),
    ]

    operations = [
        migrations.CreateModel(
            name='ItemCodeSequence',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('next_number', models.PositiveBigIntegerField(default=1)),
                ('business', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='item_code_sequence', to='businesses.business')),
            ],
        ),
        migrations.CreateModel(
            name='ItemCodeReservation',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('code', models.CharField(max_length=50)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('consumed_at', models.DateTimeField(blank=True, null=True)),
                ('business', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='item_code_reservations', to='businesses.business')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('business', 'code'), name='unique_item_code_reservation_per_business')],
            },
        ),
    ]
