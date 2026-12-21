from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("relay", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="CloudBackup",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("backup_id", models.CharField(db_index=True, max_length=64, unique=True)),
                ("tenant_key_hash", models.CharField(db_index=True, max_length=64)),
                ("hwid", models.CharField(blank=True, default="", max_length=128)),
                ("object_key", models.CharField(max_length=512)),
                ("file_name", models.CharField(max_length=255)),
                ("size_bytes", models.BigIntegerField(default=0)),
                ("sha256", models.CharField(blank=True, default="", max_length=64)),
                ("app_version", models.CharField(default="1.0.1", max_length=32)),
                ("schema_version", models.IntegerField(default=1)),
                (
                    "status",
                    models.CharField(
                        choices=[("PENDING", "Yükleniyor"), ("ACTIVE", "Aktif"), ("DELETED", "Silindi")],
                        db_index=True,
                        default="PENDING",
                        max_length=16,
                    ),
                ),
                ("created_at_utc", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "Bulut Yedeği (R2)",
                "verbose_name_plural": "Bulut Yedekleri (R2)",
                "ordering": ["-created_at_utc"],
            },
        ),
    ]
