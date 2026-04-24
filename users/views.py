import logging

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from core.throttles import AuthRateThrottle

from core.models import Company
from core.permissions import IsAuthenticatedCompanyUser, IsCompanyAdmin
from core.services import seed_company_accounts
from core.validators import validate_tax_id

from .models import CustomUser
from .serializers import (
    AcceptInviteSerializer,
    CompanySerializer,
    InviteSerializer,
    RegisterSerializer,
    TeamMemberSerializer,
)

logger = logging.getLogger(__name__)


# ── JWT cookie helpers ────────────────────────────────────────────────────────

def _set_refresh_cookie(response, refresh_token_str):
    response.set_cookie(
        key='refresh_token',
        value=refresh_token_str,
        httponly=True,
        secure=getattr(settings, 'COOKIE_SECURE', False),
        samesite='Lax',
        max_age=7 * 24 * 60 * 60,
    )


def _user_payload(user):
    return {
        'id': user.id,
        'email': user.email,
        'role': user.role,
        'company_name': user.company.name if user.company else None,
    }


# ── Custom token views with httpOnly cookie ───────────────────────────────────

class EmailTokenObtainPairSerializer(TokenObtainPairSerializer):
    username_field = CustomUser.EMAIL_FIELD

    def validate(self, attrs):
        data = super().validate(attrs)
        data['user_id'] = self.user.id
        data['role'] = self.user.role
        data['user'] = _user_payload(self.user)
        return data


class CookieTokenObtainPairView(TokenObtainPairView):
    serializer_class = EmailTokenObtainPairSerializer
    throttle_classes = [AuthRateThrottle]

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code == 200:
            refresh_token = response.data.pop('refresh', None)
            if refresh_token:
                _set_refresh_cookie(response, refresh_token)
        return response


class CookieTokenRefreshView(TokenRefreshView):
    def post(self, request, *args, **kwargs):
        refresh_from_cookie = request.COOKIES.get('refresh_token')
        data = dict(request.data)
        if 'refresh' not in data:
            if not refresh_from_cookie:
                return Response(
                    {'detail': 'Refresh token not found.'},
                    status=status.HTTP_401_UNAUTHORIZED,
                )
            data['refresh'] = refresh_from_cookie

        serializer = self.get_serializer(data=data)
        try:
            serializer.is_valid(raise_exception=True)
        except Exception:
            raise

        response_data = dict(serializer.validated_data)
        new_refresh = response_data.pop('refresh', None)
        response = Response(response_data)
        if new_refresh:
            _set_refresh_cookie(response, new_refresh)

        # Attach user object so frontend can restore session on page load
        try:
            token = AccessToken(response_data['access'])
            user = CustomUser.objects.select_related('company').get(id=token['user_id'])
            response.data['user'] = _user_payload(user)
            response.data['user_id'] = user.id
            response.data['role'] = user.role
        except Exception:
            pass

        return response


# ── Registration ──────────────────────────────────────────────────────────────

class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    @transaction.atomic
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if Company.objects.filter(ruc=data['company_ruc']).exists():
            return Response(
                {'error': 'This RUC is already registered. Please log in instead.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        company = Company.objects.create(
            name=data['company_name'],
            ruc=data['company_ruc'],
            address=data.get('company_address', ''),
        )

        seed_company_accounts(company)

        names = data['owner_name'].split(' ', 1)
        first_name = names[0]
        last_name = names[1] if len(names) > 1 else ''

        user = CustomUser.objects.create_user(
            username=data['owner_email'],
            email=data['owner_email'],
            password=data['owner_password'],
            first_name=first_name,
            last_name=last_name,
            role='admin',
            company=company,
            is_active=True,
        )

        refresh = RefreshToken.for_user(user)
        response = Response({
            'access': str(refresh.access_token),
            'user_id': user.id,
            'role': user.role,
            'user': _user_payload(user),
            'company': {
                'id': company.id,
                'name': company.name,
                'ruc': company.ruc,
            },
        }, status=status.HTTP_201_CREATED)
        _set_refresh_cookie(response, str(refresh))
        return response


# ── RUC validation endpoint ───────────────────────────────────────────────────

class ValidateRucView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = 'validate_ruc'

    def get(self, request):
        value = request.query_params.get('value', '')
        country = request.query_params.get('country', 'EC')
        try:
            validate_tax_id(value, country)
            return Response({'valid': True})
        except Exception as e:
            msg = e.messages[0] if hasattr(e, 'messages') else str(e)
            return Response({'valid': False, 'error': msg})


# ── Team management ───────────────────────────────────────────────────────────

class TeamListView(APIView):
    permission_classes = [IsCompanyAdmin]

    def get(self, request):
        users = CustomUser.objects.filter(
            company=request.user.company
        ).order_by('-is_active', 'email')
        serializer = TeamMemberSerializer(users, many=True)
        return Response(serializer.data)


class TeamInviteView(APIView):
    permission_classes = [IsCompanyAdmin]

    def post(self, request):
        serializer = InviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        names = data['name'].split(' ', 1)
        first_name = names[0]
        last_name = names[1] if len(names) > 1 else ''

        user = CustomUser.objects.create(
            username=data['email'],
            email=data['email'],
            first_name=first_name,
            last_name=last_name,
            role=data['role'],
            company=request.user.company,
            is_active=False,
        )
        user.set_unusable_password()
        user.save()

        token = signing.dumps(
            {'user_id': user.id, 'email': user.email},
            key=settings.INVITE_TOKEN_SECRET,
            salt='invite',
        )

        frontend_url = getattr(settings, 'FRONTEND_URL', 'http://localhost:5173')
        invite_url = f"{frontend_url}/accept-invite?token={token}"
        invitation_body = (
            f'Has sido invitado a unirte a ForgeFlow. '
            f'Acepta tu invitación aquí: {invite_url}'
        )

        # INTEGRATION POINT: Email delivery service
        # Development: uses Django console backend.
        # Production: configure EMAIL_HOST, EMAIL_PORT,
        # EMAIL_HOST_USER, EMAIL_HOST_PASSWORD in .env
        # Recommended providers: SendGrid, AWS SES.
        if settings.DEBUG or 'console' in getattr(settings, 'EMAIL_BACKEND', ''):
            logger.info(
                '\n'
                '=== INVITATION TOKEN (demo mode) ===\n'
                f'User:       {user.email}\n'
                f'Role:       {user.role}\n'
                f'Accept URL: {invite_url}\n'
                '=====================================\n'
            )

        try:
            send_mail(
                subject='Invitación a ForgeFlow',
                message=invitation_body,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[data['email']],
                fail_silently=False,
            )
        except Exception as e:
            logger.error(f'Invitation email failed for {user.email}: {e}')
            from core.audit import log_action
            log_action(request.user, 'user.invited', user)
            return Response(
                {
                    'detail': (
                        'El miembro fue creado pero no se pudo enviar el correo de invitación. '
                        'Contacte al administrador.'
                    ),
                    'user': TeamMemberSerializer(user).data,
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        from core.audit import log_action
        log_action(request.user, 'user.invited', user)

        return Response(
            {
                'message': f"Invitation sent to {data['email']}",
                'user': TeamMemberSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )


class TeamDeactivateView(APIView):
    permission_classes = [IsCompanyAdmin]

    def delete(self, request, user_id):
        if user_id == request.user.id:
            return Response(
                {'error': 'You cannot deactivate your own account.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            user = CustomUser.objects.get(id=user_id, company=request.user.company)
        except CustomUser.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)

        user.is_active = False
        user.save(update_fields=['is_active'])

        # Blacklist all outstanding tokens for this user
        from rest_framework_simplejwt.token_blacklist.models import (
            BlacklistedToken, OutstandingToken,
        )
        for token in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=token)

        from core.audit import log_action
        log_action(request.user, 'user.deactivated', user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class TeamReactivateView(APIView):
    permission_classes = [IsCompanyAdmin]

    def post(self, request, user_id):
        try:
            user = CustomUser.objects.get(id=user_id, company=request.user.company)
        except CustomUser.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)

        if user.id == request.user.id:
            return Response(
                {'error': 'Cannot reactivate yourself.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.is_active = True
        user.set_unusable_password()
        user.save(update_fields=['is_active', 'password'])

        token = signing.dumps(
            {'user_id': user.id, 'email': user.email},
            key=settings.INVITE_TOKEN_SECRET,
            salt='invite',
        )

        frontend_url = getattr(settings, 'FRONTEND_URL', 'http://localhost:5173')
        invite_url = f"{frontend_url}/accept-invite?token={token}"

        if settings.DEBUG or 'console' in getattr(settings, 'EMAIL_BACKEND', ''):
            logger.info(
                '\n'
                '=== REACTIVATION TOKEN (demo mode) ===\n'
                f'User:       {user.email}\n'
                f'Accept URL: {invite_url}\n'
                '=======================================\n'
            )

        try:
            send_mail(
                subject='Reactivación de cuenta ForgeFlow',
                message=f'Tu cuenta ha sido reactivada. Establece tu nueva contraseña aquí: {invite_url}',
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=False,
            )
        except Exception as e:
            logger.error(f'Reactivation email failed for {user.email}: {e}')

        from core.audit import log_action
        log_action(request.user, 'user.reactivated', user)
        return Response(TeamMemberSerializer(user).data)


# ── Accept invitation ─────────────────────────────────────────────────────────

class AcceptInviteView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = AcceptInviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            payload = signing.loads(
                data['token'],
                key=settings.INVITE_TOKEN_SECRET,
                salt='invite',
                max_age=48 * 60 * 60,
            )
        except signing.SignatureExpired:
            return Response(
                {'error': 'Invitation has expired.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except signing.BadSignature:
            return Response(
                {'error': 'Invalid invitation token.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            user = CustomUser.objects.get(id=payload['user_id'], email=payload['email'])
        except CustomUser.DoesNotExist:
            return Response({'error': 'Invalid invitation token.'}, status=status.HTTP_400_BAD_REQUEST)

        user.is_active = True
        user.set_password(data['password'])
        user.save()

        refresh = RefreshToken.for_user(user)
        response = Response({'access': str(refresh.access_token)})
        _set_refresh_cookie(response, str(refresh))
        return response


# ── Company profile ───────────────────────────────────────────────────────────

class CompanyProfileView(APIView):
    def get_permissions(self):
        if self.request.method == 'PUT':
            return [IsCompanyAdmin()]
        return [IsAuthenticatedCompanyUser()]

    def get(self, request):
        serializer = CompanySerializer(request.user.company)
        return Response(serializer.data)

    def put(self, request):
        company = request.user.company
        READONLY = {'ruc', 'plan', 'country', 'is_active'}
        for field in READONLY:
            request.data.pop(field, None)

        serializer = CompanySerializer(company, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        for attr in ('name', 'address', 'phone', 'tax_rate'):
            if attr in serializer.validated_data:
                setattr(company, attr, serializer.validated_data[attr])
        company.save()

        from core.audit import log_action
        log_action(request.user, 'company.updated', company)

        return Response(CompanySerializer(company).data)
