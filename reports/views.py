import csv
import io
from datetime import date, timedelta

from django.db.models import Sum
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from accounting.models import Account, JournalEntry, JournalEntryLine
from core.permissions import IsAccountantOrAbove
from invoicing.models import Invoice


def _parse_date(value, default=None):
    if not value:
        return default
    try:
        return date.fromisoformat(value)
    except ValueError:
        return default


def _get_format(request):
    return request.query_params.get('format', 'json')


class JournalReportView(APIView):
    permission_classes = [IsAccountantOrAbove]

    def get(self, request):
        company = request.user.company
        date_from = _parse_date(request.query_params.get('date_from'))
        date_to = _parse_date(request.query_params.get('date_to'))

        qs = JournalEntry.objects.filter(
            company=company, is_posted=True
        ).prefetch_related(
            'journalentryline_set__account'
        ).select_related('invoice').order_by('date')

        if date_from:
            qs = qs.filter(date__gte=date_from)
        if date_to:
            qs = qs.filter(date__lte=date_to)

        entries = []
        for entry in qs:
            lines = []
            for line in entry.journalentryline_set.all():
                lines.append({
                    'account_code': line.account.code,
                    'account_name': line.account.name,
                    'debit': str(line.debit),
                    'credit': str(line.credit),
                })
            entries.append({
                'id': entry.id,
                'date': str(entry.date),
                'description': entry.description,
                'invoice_number': entry.invoice.invoice_number if entry.invoice else None,
                'lines': lines,
            })

        fmt = _get_format(request)
        if fmt == 'pdf':
            return _journal_pdf(entries, date_from, date_to)
        if fmt == 'csv':
            return _journal_csv(entries)

        from core.pagination import StandardPagination
        paginator = StandardPagination()
        result = paginator.paginate_queryset(entries, request)
        return paginator.get_paginated_response(result)


def _journal_pdf(entries, date_from, date_to):
    try:
        import weasyprint
    except ImportError:
        return HttpResponse('WeasyPrint not installed.', status=503)
    html = render_to_string('reports/journal.html', {
        'entries': entries, 'date_from': date_from, 'date_to': date_to,
    })
    pdf = weasyprint.HTML(string=html).write_pdf()
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        f'attachment; filename="diario_{date_from}_{date_to}.pdf"'
    )
    return response


def _journal_csv(entries):
    output = io.StringIO()
    writer = csv.writer(output)
    headers = ['Fecha', 'Descripción', 'Número de Factura', 'Cuenta', 'Nombre Cuenta', 'Débito', 'Crédito']
    writer.writerow(headers)
    for entry in entries:
        for line in entry['lines']:
            writer.writerow([
                entry['date'], entry['description'], entry['invoice_number'] or '',
                line['account_code'], line['account_name'], line['debit'], line['credit'],
            ])
    response = HttpResponse(output.getvalue(), content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="diario.csv"'
    return response


class TrialBalanceReportView(APIView):
    permission_classes = [IsAccountantOrAbove]

    def get(self, request):
        company = request.user.company
        date_from = _parse_date(request.query_params.get('date_from'))
        date_to = _parse_date(request.query_params.get('date_to'), default=timezone.localdate())

        # Cumulative from inception to date_to
        line_qs = JournalEntryLine.objects.filter(
            journal_entry__company=company,
            journal_entry__is_posted=True,
            journal_entry__date__lte=date_to,
        ).select_related('account')

        if date_from:
            # Filter to accounts with activity in range, but balances are cumulative
            active_account_ids = JournalEntryLine.objects.filter(
                journal_entry__company=company,
                journal_entry__is_posted=True,
                journal_entry__date__gte=date_from,
                journal_entry__date__lte=date_to,
            ).values_list('account_id', flat=True).distinct()
            line_qs = line_qs.filter(account_id__in=active_account_ids)

        aggregated = line_qs.values(
            'account__code', 'account__name', 'account__account_type'
        ).annotate(
            total_debit=Sum('debit'),
            total_credit=Sum('credit'),
        ).order_by('account__code')

        DEBIT_NORMAL = ('ASSET', 'EXPENSE')
        rows = []
        grand_debit = 0
        grand_credit = 0

        for row in aggregated:
            d = float(row['total_debit'] or 0)
            c = float(row['total_credit'] or 0)
            if row['account__account_type'] in DEBIT_NORMAL:
                balance = d - c
            else:
                balance = c - d
            rows.append({
                'account_code': row['account__code'],
                'account_name': row['account__name'],
                'account_type': row['account__account_type'],
                'total_debit': round(d, 2),
                'total_credit': round(c, 2),
                'balance': round(balance, 2),
            })
            grand_debit += d
            grand_credit += c

        result = {
            'report_type': 'cumulative',
            'balance_date': str(date_to),
            'date_from': str(date_from) if date_from else None,
            'rows': rows,
            'summary': {
                'total_debit': round(grand_debit, 2),
                'total_credit': round(grand_credit, 2),
                'is_balanced': round(grand_debit, 2) == round(grand_credit, 2),
            },
        }

        fmt = _get_format(request)
        if fmt == 'pdf':
            return _trial_balance_pdf(result)
        if fmt == 'csv':
            return _trial_balance_csv(result)
        return Response(result)


def _trial_balance_pdf(data):
    try:
        import weasyprint
    except ImportError:
        return HttpResponse('WeasyPrint not installed.', status=503)
    html = render_to_string('reports/trial_balance.html', data)
    pdf = weasyprint.HTML(string=html).write_pdf()
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        f'attachment; filename="balance_comprobacion_{data["balance_date"]}.pdf"'
    )
    return response


def _trial_balance_csv(data):
    output = io.StringIO()
    writer = csv.writer(output)
    headers = ['Código', 'Nombre', 'Tipo', 'Total Débito', 'Total Crédito', 'Saldo']
    writer.writerow(headers)
    for row in data['rows']:
        writer.writerow([
            row['account_code'], row['account_name'], row['account_type'],
            row['total_debit'], row['total_credit'], row['balance'],
        ])
    writer.writerow(['', 'TOTAL', '', data['summary']['total_debit'], data['summary']['total_credit'], ''])
    response = HttpResponse(output.getvalue(), content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="balance_comprobacion.csv"'
    return response


class SalesReportView(APIView):
    permission_classes = [IsAccountantOrAbove]

    def get(self, request):
        company = request.user.company
        date_from = _parse_date(request.query_params.get('date_from'))
        date_to = _parse_date(request.query_params.get('date_to'))

        qs = Invoice.objects.filter(
            company=company, status__in=['issued', 'paid']
        ).select_related('client')

        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)

        agg = qs.aggregate(
            total_subtotal_standard=Sum('subtotal_standard'),
            total_subtotal_zero=Sum('subtotal_zero'),
            total_subtotal_exempt=Sum('subtotal_exempt'),
            total_discounts=Sum('discount_amount'),
            total_tax_collected=Sum('tax_amount'),
            total_revenue=Sum('total_amount'),
        )

        invoice_list = [{
            'invoice_number': inv.invoice_number,
            'date': str(inv.date),
            'client_name': inv.client.name if inv.client else '',
            'status': inv.status,
            'total_amount': str(inv.total_amount),
        } for inv in qs.order_by('-created_at')]

        result = {
            'total_invoices': qs.count(),
            'total_subtotal_standard': str(agg['total_subtotal_standard'] or 0),
            'total_subtotal_zero': str(agg['total_subtotal_zero'] or 0),
            'total_subtotal_exempt': str(agg['total_subtotal_exempt'] or 0),
            'total_discounts': str(agg['total_discounts'] or 0),
            'total_tax_collected': str(agg['total_tax_collected'] or 0),
            'total_revenue': str(agg['total_revenue'] or 0),
            'invoices': invoice_list,
        }

        fmt = _get_format(request)
        if fmt == 'pdf':
            return _sales_pdf(result, date_from, date_to)
        if fmt == 'csv':
            return _sales_csv(invoice_list)

        from core.pagination import StandardPagination
        paginator = StandardPagination()
        paginated = paginator.paginate_queryset(invoice_list, request)
        resp = paginator.get_paginated_response(paginated)
        resp.data.update({k: v for k, v in result.items() if k != 'invoices'})
        return resp


def _sales_pdf(data, date_from, date_to):
    try:
        import weasyprint
    except ImportError:
        return HttpResponse('WeasyPrint not installed.', status=503)
    html = render_to_string('reports/sales.html', {**data, 'date_from': date_from, 'date_to': date_to})
    pdf = weasyprint.HTML(string=html).write_pdf()
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        f'attachment; filename="ventas_{date_from}_{date_to}.pdf"'
    )
    return response


def _sales_csv(invoice_list):
    output = io.StringIO()
    writer = csv.writer(output)
    headers = ['Número', 'Fecha', 'Cliente', 'Estado', 'Total']
    writer.writerow(headers)
    for inv in invoice_list:
        writer.writerow([
            inv['invoice_number'], inv['date'], inv['client_name'],
            inv['status'], inv['total_amount'],
        ])
    response = HttpResponse(output.getvalue(), content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="ventas.csv"'
    return response


class AgingReportView(APIView):
    permission_classes = [IsAccountantOrAbove]

    def get(self, request):
        company = request.user.company
        today = timezone.localdate()

        invoices = Invoice.objects.filter(
            company=company, status='issued'
        ).select_related('client')

        buckets = {
            'current': {'label': '0-30 días', 'count': 0, 'total_amount': 0, 'invoices': []},
            'overdue_1': {'label': '31-60 días', 'count': 0, 'total_amount': 0, 'invoices': []},
            'overdue_2': {'label': '61-90 días', 'count': 0, 'total_amount': 0, 'invoices': []},
            'overdue_3': {'label': 'Más de 90 días', 'count': 0, 'total_amount': 0, 'invoices': []},
        }

        for inv in invoices:
            issue_date = inv.issued_at.date() if inv.issued_at else inv.date
            days = (today - issue_date).days
            entry = {
                'invoice_number': inv.invoice_number,
                'client_name': inv.client.name if inv.client else '',
                'issue_date': str(issue_date),
                'days_outstanding': days,
                'total_amount': str(inv.total_amount),
            }
            if days <= 30:
                key = 'current'
            elif days <= 60:
                key = 'overdue_1'
            elif days <= 90:
                key = 'overdue_2'
            else:
                key = 'overdue_3'
            buckets[key]['count'] += 1
            buckets[key]['total_amount'] += float(inv.total_amount)
            buckets[key]['invoices'].append(entry)

        for b in buckets.values():
            b['total_amount'] = round(b['total_amount'], 2)

        result = {'buckets': buckets, 'as_of': str(today)}

        fmt = _get_format(request)
        if fmt == 'pdf':
            return _aging_pdf(result)
        if fmt == 'csv':
            return _aging_csv(buckets)
        return Response(result)


def _aging_pdf(data):
    try:
        import weasyprint
    except ImportError:
        return HttpResponse('WeasyPrint not installed.', status=503)
    html = render_to_string('reports/aging.html', data)
    pdf = weasyprint.HTML(string=html).write_pdf()
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="aging_{data["as_of"]}.pdf"'
    return response


def _aging_csv(buckets):
    output = io.StringIO()
    writer = csv.writer(output)
    headers = ['Grupo', 'Número', 'Cliente', 'Fecha Emisión', 'Días Vencido', 'Total']
    writer.writerow(headers)
    for key, bucket in buckets.items():
        for inv in bucket['invoices']:
            writer.writerow([
                bucket['label'], inv['invoice_number'], inv['client_name'],
                inv['issue_date'], inv['days_outstanding'], inv['total_amount'],
            ])
    response = HttpResponse(output.getvalue(), content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="cuentas_por_cobrar.csv"'
    return response
