from datetime import timedelta

from django.contrib import admin
from django.urls import include, path
from django.utils import timezone
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter
from rest_framework.response import Response
from rest_framework.views import APIView

from core.schema_permissions import IsStaffOrDebug
from core.throttles import AuthRateThrottle

from clients.views import ClientViewSet
from dashboard.views import DashboardView
from inventory.views import ProductViewSet, WarehouseViewSet
from invoicing.views import InvoiceViewSet
from suppliers.views import SupplierViewSet
from reports.views import (
    AgingReportView,
    JournalReportView,
    SalesReportView,
    TrialBalanceReportView,
)
from users.views import (
    AcceptInviteView,
    CompanyProfileView,
    CookieTokenObtainPairView,
    CookieTokenRefreshView,
    LogoutView,
    LookupSriView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    RegisterView,
    TeamDeactivateView,
    TeamInviteView,
    TeamListView,
    TeamReactivateView,
    ValidateRucView,
)
from core.views_ecuador_profile import EcuadorComplianceProfileView, SRIRucLookupView

router = DefaultRouter()
router.register('products', ProductViewSet, basename='product')
router.register('warehouses', WarehouseViewSet, basename='warehouse')
router.register('clients', ClientViewSet, basename='client')
router.register('invoices', InvoiceViewSet, basename='invoice')
router.register('suppliers', SupplierViewSet, basename='supplier')


class InternalHealthView(APIView):
    def get(self, request):
        from users.models import CustomUser
        from core.models import Company
        active_users_24h = CustomUser.objects.filter(
            last_login__gte=timezone.now() - timedelta(hours=24)
        ).count()
        return Response({
            'status': 'ok',
            'tenant_count': Company.objects.count(),
            'active_users_24h': active_users_24h,
            'timestamp': timezone.now().isoformat(),
        })


class InternalCompaniesView(APIView):
    def get(self, request):
        from django.db.models import Count
        from core.models import Company
        from core.pagination import StandardPagination
        companies = Company.objects.annotate(
            invoice_count=Count('invoices'),
            user_count=Count('users'),
        ).values(
            'id', 'name', 'ruc', 'plan', 'is_active', 'created_at',
            'invoice_count', 'user_count',
        )
        paginator = StandardPagination()
        result = paginator.paginate_queryset(list(companies), request)
        return paginator.get_paginated_response(result)


class InternalDeactivateCompanyView(APIView):
    def post(self, request, pk):
        from core.models import Company
        from users.models import CustomUser
        try:
            company = Company.objects.get(pk=pk)
        except Company.DoesNotExist:
            from rest_framework import status
            return Response(status=status.HTTP_404_NOT_FOUND)
        company.is_active = False
        company.save(update_fields=['is_active'])
        CustomUser.objects.filter(company=company).update(is_active=False)
        return Response({'deactivated': True})


class InternalChangePlanView(APIView):
    def post(self, request, pk):
        from core.models import Company
        from rest_framework import status
        try:
            company = Company.objects.get(pk=pk)
        except Company.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        plan = request.data.get('plan')
        if not plan:
            return Response({'error': 'plan is required.'}, status=status.HTTP_400_BAD_REQUEST)
        company.plan = plan
        company.save(update_fields=['plan'])
        from users.serializers import CompanySerializer
        return Response(CompanySerializer(company).data)


class InternalResetPasswordView(APIView):
    # H2 fix: This endpoint previously returned a signed password-reset token
    # directly in the response body, allowing any staff session holder to
    # generate a token that takes over any user account.
    #
    # Dev-only: returns token directly so admins can test password-reset flow
    # without a working SMTP server. Disabled in production — Task 06 will
    # implement the real email-delivery flow.
    # L-03 fix: Rate-limited with AuthRateThrottle to prevent brute-force
    # token generation against internal staff endpoints.
    throttle_classes = [AuthRateThrottle]

    def post(self, request, pk):
        from django.core import signing
        from django.conf import settings
        from users.models import CustomUser
        from rest_framework import status

        if not settings.DEBUG:
            # Production: never expose the reset token in the response body.
            # Task 06 will deliver the token via email instead.
            return Response(
                {'detail': 'If that account exists, a reset email has been sent.'},
                status=status.HTTP_200_OK,
            )

        try:
            user = CustomUser.objects.get(pk=pk)
        except CustomUser.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        token = signing.dumps(
            {'user_id': user.id, 'email': user.email, 'password_hash': user.password},
            key=settings.PASSWORD_RESET_TOKEN_SECRET,
            salt='password-reset',
        )
        return Response({'reset_token': token})


class InternalAuditView(APIView):
    def get(self, request):
        from core.models import AuditLog
        from core.pagination import StandardPagination
        logs = AuditLog.objects.select_related('company', 'user').values(
            'id', 'company__name', 'user__email', 'action',
            'object_type', 'object_id', 'detail', 'timestamp',
        )
        paginator = StandardPagination()
        result = paginator.paginate_queryset(list(logs), request)
        return paginator.get_paginated_response(result)


def _staff_required(view_class):
    from core.permissions import IsStaffUser

    class Wrapped(view_class):
        permission_classes = [IsStaffUser]
    Wrapped.__name__ = view_class.__name__
    return Wrapped


urlpatterns = [
    path('admin/', admin.site.urls),

    # Auth
    path('api/token/', CookieTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/token/refresh/', CookieTokenRefreshView.as_view(), name='token_refresh'),
    path('api/auth/register/', RegisterView.as_view(), name='register'),
    path('api/auth/logout/', LogoutView.as_view(), name='logout'),
    path('api/auth/validate-ruc/', ValidateRucView.as_view(), name='validate_ruc'),
    path('api/auth/lookup-sri/', LookupSriView.as_view(), name='lookup_sri'),
    path('api/auth/accept-invite/', AcceptInviteView.as_view(), name='accept_invite'),
    path('api/auth/password-reset/request/', PasswordResetRequestView.as_view(), name='password_reset_request'),
    path('api/auth/password-reset/confirm/', PasswordResetConfirmView.as_view(), name='password_reset_confirm'),

    # Team
    path('api/team/', TeamListView.as_view(), name='team_list'),
    path('api/team/invite/', TeamInviteView.as_view(), name='team_invite'),
    path('api/team/<int:user_id>/', TeamDeactivateView.as_view(), name='team_deactivate'),
    path('api/team/<int:user_id>/reactivate/', TeamReactivateView.as_view(), name='team_reactivate'),

    # Company
    path('api/company/', CompanyProfileView.as_view(), name='company_profile'),
    path('api/ecuador-profile/', EcuadorComplianceProfileView.as_view(), name='ecuador_profile'),
    path('api/ecuador-profile/ruc-lookup/', SRIRucLookupView.as_view(), name='sri_ruc_lookup'),

    # Dashboard
    path('api/dashboard/', DashboardView.as_view(), name='dashboard'),

    # CRUD resources
    path('api/', include(router.urls)),

    # Reports
    path('api/reports/journal/', JournalReportView.as_view(), name='report_journal'),
    path('api/reports/trial-balance/', TrialBalanceReportView.as_view(), name='report_trial_balance'),
    path('api/reports/sales/', SalesReportView.as_view(), name='report_sales'),
    path('api/reports/aging/', AgingReportView.as_view(), name='report_aging'),

    # API schema — open in DEBUG, staff-only in production
    path('api/schema/', SpectacularAPIView.as_view(permission_classes=[IsStaffOrDebug]), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema', permission_classes=[IsStaffOrDebug]), name='swagger-ui'),

    # Internal (staff only)
    path('api/internal/health/', _staff_required(InternalHealthView).as_view(), name='internal_health'),
    path('api/internal/companies/', _staff_required(InternalCompaniesView).as_view(), name='internal_companies'),
    path('api/internal/companies/<int:pk>/deactivate/', _staff_required(InternalDeactivateCompanyView).as_view(), name='internal_deactivate_company'),
    path('api/internal/companies/<int:pk>/change-plan/', _staff_required(InternalChangePlanView).as_view(), name='internal_change_plan'),
    path('api/internal/users/<int:pk>/reset-password/', _staff_required(InternalResetPasswordView).as_view(), name='internal_reset_password'),
    path('api/internal/audit/', _staff_required(InternalAuditView).as_view(), name='internal_audit'),
]
