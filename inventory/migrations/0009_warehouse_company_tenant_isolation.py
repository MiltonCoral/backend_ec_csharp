"""
Migration 0009: Add company FK to Warehouse (tenant isolation fix).

Strategy: pre-production backfill.
  Step 1 — add company as nullable FK (zero risk)
  Step 2 — assign all existing warehouse rows to Company.objects.first()
            (safe: no real customer data exists at this point)
  Step 3 — promote to NOT NULL
  Step 4 — replace global name uniqueness with per-company uniqueness
  Step 5 — fix Product.warehouse on_delete from CASCADE to SET_NULL

Founder approval required before running: manage.py migrate
"""

from django.db import migrations, models
import django.db.models.deletion


def backfill_warehouse_companies(apps, schema_editor):
    """
    Pre-production only: assign all Warehouse rows without a company
    to the first Company found. If no Company exists, skip (empty dev DB).
    If warehouses exist but no Company exists, raises to fail loudly.
    """
    Warehouse = apps.get_model("inventory", "Warehouse")
    Company = apps.get_model("core", "Company")

    unassigned = Warehouse.objects.filter(company__isnull=True)
    if not unassigned.exists():
        return

    first_company = Company.objects.first()
    if first_company is None:
        raise Exception(
            "Migration 0009: Warehouse rows exist without a company, "
            "but no Company rows exist to assign them to. "
            "Delete all Warehouse rows or create a Company row first."
        )
    unassigned.update(company=first_company)


class Migration(migrations.Migration):

    dependencies = [
        ("inventory", "0008_product_supplier"),
        ("core", "0002_company_country_auditlog"),
    ]

    operations = [
        # Op1: Add nullable company FK to Warehouse
        migrations.AddField(
            model_name="warehouse",
            name="company",
            field=models.ForeignKey(
                "core.Company",
                null=True,
                blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="warehouses",
            ),
        ),

        # Op2: Backfill — assign existing rows to first company
        migrations.RunPython(
            backfill_warehouse_companies,
            reverse_code=migrations.RunPython.noop,
        ),

        # Op3: Promote company to NOT NULL
        migrations.AlterField(
            model_name="warehouse",
            name="company",
            field=models.ForeignKey(
                "core.Company",
                null=False,
                blank=False,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="warehouses",
            ),
        ),

        # Op4: Remove global unique constraint from Warehouse.name
        migrations.AlterField(
            model_name="warehouse",
            name="name",
            field=models.CharField(max_length=255),
        ),

        # Op5: Add per-company unique constraint on (company, name)
        migrations.AddConstraint(
            model_name="warehouse",
            constraint=models.UniqueConstraint(
                fields=["company", "name"],
                name="unique_warehouse_name_per_company",
            ),
        ),

        # Op6: Change Product.warehouse on_delete from CASCADE to SET_NULL
        migrations.AlterField(
            model_name="product",
            name="warehouse",
            field=models.ForeignKey(
                "inventory.Warehouse",
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
            ),
        ),
    ]
