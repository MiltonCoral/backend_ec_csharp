import calendar
from datetime import date
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from inventory.models import Product
from invoicing.models import Invoice


class DashboardView(APIView):
    def get(self, request):
        company = request.user.company
        today = timezone.localdate()

        sales_this_month = (
            Invoice.objects.filter(
                company=company,
                status__in=['issued', 'paid'],
                created_at__year=today.year,
                created_at__month=today.month,
            ).aggregate(total=Sum('total_amount'))['total']
        ) or Decimal('0.00')

        invoices_this_month = Invoice.objects.filter(
            company=company,
            created_at__year=today.year,
            created_at__month=today.month,
        ).count()

        pending_invoices = Invoice.objects.filter(
            company=company,
            status='issued',
        ).count()

        low_stock_products = Product.objects.filter(
            company=company, product_type='product', stock_quantity__lt=5, is_active=True,
        ).values('id', 'name', 'stock_quantity').order_by('stock_quantity')

        recent_invoices = list(
            Invoice.objects.filter(company=company)
            .select_related('client')
            .order_by('-created_at')
            .values('id', 'sequential', 'establishment', 'emission_point',
                    'status', 'total_amount', 'date', 'client__name')[:5]
        )

        # sales_by_day — one annotated query, then zero-fill every day in month
        daily_sales = (
            Invoice.objects.filter(
                company=company,
                status__in=['issued', 'paid'],
                created_at__year=today.year,
                created_at__month=today.month,
            )
            .annotate(day=TruncDate('created_at'))
            .values('day')
            .annotate(total=Sum('total_amount'))
            .order_by('day')
        )
        days_in_month = calendar.monthrange(today.year, today.month)[1]
        sales_map = {row['day']: row['total'] for row in daily_sales}
        sales_by_day = [
            {
                'day': date(today.year, today.month, d).isoformat(),
                'total': str(sales_map.get(date(today.year, today.month, d), Decimal('0.00'))),
            }
            for d in range(1, days_in_month + 1)
        ]

        # invoice_status_breakdown — count by status, current month, company-scoped
        breakdown = (
            Invoice.objects.filter(
                company=company,
                created_at__year=today.year,
                created_at__month=today.month,
            )
            .values('status')
            .annotate(count=Count('id'))
        )
        status_map = {row['status']: row['count'] for row in breakdown}
        invoice_status_breakdown = {
            'draft':     status_map.get('draft', 0),
            'issued':    status_map.get('issued', 0),
            'paid':      status_map.get('paid', 0),
            'cancelled': status_map.get('cancelled', 0),
        }

        return Response({
            'sales_this_month': sales_this_month,
            'invoices_this_month': invoices_this_month,
            'pending_invoices': pending_invoices,
            'low_stock_alerts': list(low_stock_products),
            'recent_invoices': recent_invoices,
            'sales_by_day': sales_by_day,
            'invoice_status_breakdown': invoice_status_breakdown,
        })
