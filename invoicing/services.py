from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounting.models import Account, JournalEntry, JournalEntryLine
from core.models import Company
from inventory.models import InventoryMovement
from .models import EcuadorianInvoiceDetails, Invoice
from .utils import calculate_invoice_totals, generate_access_key


class InvoicePostingError(Exception):
    pass


@transaction.atomic
def post_invoice_transaction(invoice_id, user=None):
    invoice = Invoice.objects.select_related('company', 'client').get(id=invoice_id)

    if invoice.status != 'draft':
        raise InvoicePostingError(
            f"Cannot post invoice {invoice_id}: status is '{invoice.status}', expected 'draft'."
        )

    lines = list(invoice.invoiceline_set.select_related('product').all())

    # Stock guard: validate all physical products before any write
    for line in lines:
        if line.product.product_type == 'product':
            if line.product.stock_quantity < line.quantity:
                raise InvoicePostingError(
                    f"Insufficient stock for '{line.product.name}': "
                    f"available {line.product.stock_quantity}, requested {line.quantity}."
                )

    # Atomic sequential counter — lock the company row
    company = Company.objects.select_for_update().get(pk=invoice.company_id)
    company.last_invoice_sequential += 1
    company.save(update_fields=['last_invoice_sequential'])

    # Snapshot cost at time of sale (price is already locked from draft creation)
    for line in lines:
        line.cost_at_time_of_sale = line.product.cost
        line.save(update_fields=['cost_at_time_of_sale'])

    # Recalculate totals from stored line data
    totals = calculate_invoice_totals(lines, invoice.discount_rate, company.tax_rate)

    # Issue the invoice
    invoice.sequential = company.last_invoice_sequential
    invoice.subtotal = totals['subtotal']
    invoice.subtotal_standard = totals['subtotal_standard']
    invoice.subtotal_zero = totals['subtotal_zero']
    invoice.subtotal_exempt = totals['subtotal_exempt']
    invoice.discount_amount = totals['discount_amount']
    invoice.tax_amount = totals['tax_amount']
    invoice.total_amount = totals['total_amount']
    invoice.status = 'issued'
    invoice.issued_at = timezone.now()
    invoice.save(update_fields=[
        'sequential', 'subtotal', 'subtotal_standard', 'subtotal_zero', 'subtotal_exempt',
        'discount_amount', 'tax_amount', 'total_amount', 'status', 'issued_at',
    ])

    # Auto-create EcuadorianInvoiceDetails and generate claveAcceso (PRUEBAS environment).
    # PRODUCCION requires a company compliance profile — deferred to post-MVP.
    _env = "PRUEBAS"
    _sri, _created = EcuadorianInvoiceDetails.objects.get_or_create(
        invoice=invoice,
        defaults={
            "access_key": "",
            "environment": _env,
            "emission_type": "1",
            "establishment": invoice.establishment,
            "emission_point": invoice.emission_point,
            "document_type": "01",
            "numeric_code": "",
        },
    )
    _valid_key = (
        _sri.access_key
        and len(_sri.access_key) == 49
        and _sri.access_key.isdigit()
    )
    if not _valid_key:
        _sri.access_key = generate_access_key(invoice, _sri)
        _sri.save(update_fields=["access_key", "numeric_code"])

    # Inventory movements and stock decrement (physical products only)
    for line in lines:
        if line.product.product_type == 'product':
            InventoryMovement.objects.create(
                product=line.product,
                invoice=invoice,
                movement_type='sale',
                quantity_delta=-line.quantity,
                note=f"Sale: {invoice.invoice_number}",
            )
            line.product.stock_quantity -= line.quantity
            line.product.save(update_fields=['stock_quantity'])

    # Journal entry: AR debit, Revenue credit, IVA Payable credit
    ar_account = Account.objects.get(code='1.1.2', company=company)
    revenue_account = Account.objects.get(code='4.1.1', company=company)
    iva_account = Account.objects.get(code='2.1.3', company=company)

    journal_entry = JournalEntry.objects.create(
        company=company,
        invoice=invoice,
        date=invoice.date,
        description=f"Sale: {invoice.invoice_number}",
        is_posted=True,
    )
    JournalEntryLine.objects.create(
        journal_entry=journal_entry, account=ar_account, debit=invoice.total_amount,
    )
    JournalEntryLine.objects.create(
        journal_entry=journal_entry, account=revenue_account, credit=invoice.subtotal,
    )
    JournalEntryLine.objects.create(
        journal_entry=journal_entry, account=iva_account, credit=invoice.tax_amount,
    )

    if user is not None:
        from core.audit import log_action
        log_action(user, 'invoice.issued', invoice)

    return invoice


@transaction.atomic
def pay_invoice(invoice, user=None):
    if invoice.status != 'issued':
        raise InvoicePostingError(
            f"Cannot mark as paid: status is '{invoice.status}'."
        )
    invoice.status = 'paid'
    invoice.paid_at = timezone.now()
    invoice.save(update_fields=['status', 'paid_at'])
    if user is not None:
        from core.audit import log_action
        log_action(user, 'invoice.paid', invoice)
    return invoice


def cancel_invoice(invoice, user=None):
    with transaction.atomic():
        if invoice.status == 'cancelled':
            raise InvoicePostingError("Invoice is already cancelled.")
        if invoice.status in ('issued', 'paid'):
            # Reverse inventory movements
            for movement in invoice.inventory_movements.select_related('product').all():
                reversal_qty = -movement.quantity_delta
                InventoryMovement.objects.create(
                    product=movement.product,
                    invoice=invoice,
                    movement_type='reversal',
                    quantity_delta=reversal_qty,
                    note=f"Reversal: {invoice.invoice_number}",
                )
                movement.product.stock_quantity += reversal_qty
                movement.product.save(update_fields=['stock_quantity'])

            # Reversal journal entry: mirrors and zeroes the issuance entry
            company = invoice.company
            try:
                ar_account = Account.objects.get(code='1.1.2', company=company)
            except Account.DoesNotExist:
                raise ValidationError({'account': "Required account '1.1.2' not found."})
            try:
                revenue_account = Account.objects.get(code='4.1.1', company=company)
            except Account.DoesNotExist:
                raise ValidationError({'account': "Required account '4.1.1' not found."})
            try:
                iva_account = Account.objects.get(code='2.1.3', company=company)
            except Account.DoesNotExist:
                raise ValidationError({'account': "Required account '2.1.3' not found."})

            revenue_debit = invoice.subtotal - invoice.discount_amount
            total_debits = revenue_debit + invoice.tax_amount
            if total_debits != invoice.total_amount:
                raise ValidationError(
                    f"Reversal journal entry does not balance: "
                    f"debits={total_debits}, credits={invoice.total_amount}."
                )

            reversal_entry = JournalEntry.objects.create(
                company=company,
                invoice=invoice,
                date=timezone.localdate(),
                description=f"Reversal — Invoice {invoice.invoice_number} cancelled.",
                is_posted=True,
            )
            JournalEntryLine.objects.create(
                journal_entry=reversal_entry, account=revenue_account, debit=revenue_debit,
            )
            JournalEntryLine.objects.create(
                journal_entry=reversal_entry, account=iva_account, debit=invoice.tax_amount,
            )
            JournalEntryLine.objects.create(
                journal_entry=reversal_entry, account=ar_account, credit=invoice.total_amount,
            )

        invoice.status = 'cancelled'
        invoice.save(update_fields=['status'])

    # Audit log runs outside the transaction
    if user is not None:
        from core.audit import log_action
        log_action(user, 'invoice.cancelled', invoice)
    return invoice
