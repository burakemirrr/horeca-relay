from django.db import migrations, models
import django.db.models.deletion
import relay.models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="RelayTenant",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("business_code", models.CharField(db_index=True, default=relay.models.generate_business_code, max_length=24, unique=True)),
                ("pin_code", models.CharField(default=relay.models.generate_random_pin, max_length=16)),
                ("host_token", models.CharField(db_index=True, default=relay.models.generate_token, max_length=64, unique=True)),
                ("license_key_hash", models.CharField(db_index=True, max_length=64)),
                ("hwid", models.CharField(db_index=True, max_length=128)),
                ("company_name", models.CharField(default="SKYWOLF MAJORSHELL", max_length=255)),
                ("computer_name", models.CharField(blank=True, default="", max_length=128)),
                ("db_revision", models.BigIntegerField(default=0)),
                ("host_last_seen", models.DateTimeField(blank=True, null=True)),
                ("snapshot_filename", models.CharField(blank=True, default="", max_length=255)),
                ("snapshot_size", models.BigIntegerField(default=0)),
                ("snapshot_updated_at", models.DateTimeField(blank=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "İşletme (Relay Odası)",
                "verbose_name_plural": "İşletmeler (Relay Odaları)",
            },
        ),
        migrations.AddConstraint(
            model_name="relaytenant",
            constraint=models.UniqueConstraint(fields=("license_key_hash", "hwid"), name="uniq_tenant_license_hwid"),
        ),
        migrations.CreateModel(
            name="RelayDevice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("device_id", models.CharField(db_index=True, max_length=128)),
                ("device_name", models.CharField(blank=True, default="Terminal", max_length=128)),
                ("client_token", models.CharField(db_index=True, default=relay.models.generate_token, max_length=64, unique=True)),
                ("last_seen", models.DateTimeField(auto_now=True)),
                ("revoked", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="devices", to="relay.relaytenant")),
            ],
            options={
                "verbose_name": "Eşleştirilmiş Cihaz",
                "verbose_name_plural": "Eşleştirilmiş Cihazlar",
            },
        ),
        migrations.AddConstraint(
            model_name="relaydevice",
            constraint=models.UniqueConstraint(fields=("tenant", "device_id"), name="uniq_tenant_device"),
        ),
        migrations.CreateModel(
            name="RelayOperation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("op_id", models.CharField(db_index=True, max_length=64)),
                ("device_id", models.CharField(blank=True, default="", max_length=128)),
                ("user_name", models.CharField(blank=True, default="", max_length=128)),
                ("command", models.CharField(max_length=128)),
                ("payload_json", models.TextField(default="{}")),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("QUEUED", "Kuyrukta (Ana PC bekleniyor)"),
                            ("APPLIED", "Ana PC'ye işlendi"),
                            ("REJECTED", "Reddedildi / Çakışma"),
                        ],
                        db_index=True,
                        default="QUEUED",
                        max_length=16,
                    ),
                ),
                ("result_message", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("applied_at", models.DateTimeField(blank=True, null=True)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="operations", to="relay.relaytenant")),
            ],
            options={
                "verbose_name": "Bulut İşlem Kuyruğu",
                "verbose_name_plural": "Bulut İşlem Kuyruğu",
                "ordering": ["id"],
            },
        ),
        migrations.AddConstraint(
            model_name="relayoperation",
            constraint=models.UniqueConstraint(fields=("tenant", "op_id"), name="uniq_tenant_op_id"),
        ),
    ]
