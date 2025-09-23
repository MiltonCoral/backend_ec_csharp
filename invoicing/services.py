# invoicing/services.py
from django.db import transaction
from inventory.models import InventoryMovement
from accounting.models import JournalEntry, JournalEntryLine, Account
from .models import Invoice, InvoiceLine

@transaction.atomic
def post_invoice_transaction(invoice_id):
    """
    Automates the inventory and accounting updates for a new invoice.
    """
    try:
        invoice = Invoice.objects.get(id=invoice_id)
        
        # Prevent double-posting
        if invoice.is_paid:
            return

        # 1. Update Inventory and calculate Cost of Goods Sold (COGS)
        cogs_amount = 0
        for line in invoice.invoiceline_set.all():
            # Create a stock 'OUT' movement for each product
            InventoryMovement.objects.create(
                product=line.product,
                movement_type='OUT',
                quantity=line.quantity,
                notes=f"Sale from Invoice #{invoice.id}"
            )
            # Reduce the product's current stock
            line.product.current_stock -= line.quantity
            line.product.save()

            # Calculate COGS for each line
            cogs_amount += line.quantity * line.product.cost

        # 2. Create the Journal Entry
        # Fetch the necessary accounts (assuming you've created them with codes in your dummy data)
        sales_revenue_account = Account.objects.get(code='401')
        ar_account = Account.objects.get(code='102') # Accounts Receivable
        cogs_account = Account.objects.get(code='501')
        inventory_account = Account.objects.get(code='103') # Inventory Asset

        # Create the main journal entry
        journal_entry = JournalEntry.objects.create(
            date=invoice.date,
            description=f"Sales transaction for Invoice #{invoice.id}"
        )

        # Create the journal entry lines (debits and credits)
        # Debit Accounts Receivable (total sale amount)
        JournalEntryLine.objects.create(
            journal_entry=journal_entry,
            account=ar_account,
            debit=invoice.total_amount
        )
        # Credit Sales Revenue (total sale amount)
        JournalEntryLine.objects.create(
            journal_entry=journal_entry,
            account=sales_revenue_account,
            credit=invoice.total_amount
        )
        # Debit COGS (cost of goods sold amount)
        JournalEntryLine.objects.create(
            journal_entry=journal_entry,
            account=cogs_account,
            debit=cogs_amount
        )
        # Credit Inventory (cost of goods sold amount)
        JournalEntryLine.objects.create(
            journal_entry=journal_entry,
            account=inventory_account,
            credit=cogs_amount
        )

        # 3. Mark the invoice as paid (or posted)
        invoice.is_paid = True
        invoice.save()

    except Exception as e:
        # If any part of the transaction fails, all changes are rolled back
        print(f"Error posting invoice: {e}")
        raise