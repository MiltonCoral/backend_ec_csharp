import logging

import requests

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
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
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
    secure = getattr(settings, 'COOKIE_SECURE', False)
    response.set_cookie(
        key='refresh_token',
        value=refresh_token_str,
        httponly=True,
        secure=secure,
        samesite='None' if secure else 'Lax',
        max_age=7 * 24 * 60 * 60,
        domain=getattr(settings, 'COOKIE_DOMAIN', None),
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
        except TokenError as e:
            raise InvalidToken(e.args[0]) from e
        except Exception as e:
            # Catches DoesNotExist when DB was wiped but browser still holds a valid-signature token
            raise InvalidToken('Token is invalid or expired') from e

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


# ── Logout ───────────────────────────────────────────────────────────────────

class LogoutView(APIView):
    """
    POST /api/auth/logout/

    Blacklists the refresh token stored in the httpOnly cookie and clears
    the cookie from the browser. Returns HTTP 200 in all cases — no cookie
    or an already-blacklisted token are both treated as successful logouts
    (idempotent operation).

    AllowAny + no authentication_classes: the user's access token may have
    already expired when they call logout, so we must not require auth.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        refresh_token_value = request.COOKIES.get('refresh_token')

        # M4 fix: authentication_classes = [] means request.user is always
        # AnonymousUser here. We must extract the user identity from the token
        # payload BEFORE blacklisting so that the audit log is not dead code.
        logged_out_user = None

        if refresh_token_value:
            try:
                token = RefreshToken(refresh_token_value)
                # Extract user_id from payload before blacklisting so we can
                # write the audit log entry after the token is invalidated.
                user_id = token.payload.get('user_id')
                token.blacklist()
                if user_id:
                    try:
                        from django.contrib.auth import get_user_model
                        User = get_user_model()
                        logged_out_user = User.objects.get(pk=user_id)
                    except Exception:
                        pass
            except TokenError:
                # Token is already invalid, expired, or blacklisted — treat as
                # a successful logout; do not expose token state to the caller.
                pass

        response = Response({'message': 'Logged out successfully.'}, status=status.HTTP_200_OK)

        # Clear the cookie using the same domain/path/samesite settings as
        # _set_refresh_cookie so the browser actually removes it.
        # M2 fix: explicit path='/' ensures the delete matches the cookie's
        # path regardless of the request URL prefix.
        secure = getattr(settings, 'COOKIE_SECURE', False)
        response.delete_cookie(
            key='refresh_token',
            path='/',
            samesite='None' if secure else 'Lax',
            domain=getattr(settings, 'COOKIE_DOMAIN', None),
        )

        if logged_out_user is not None:
            from core.audit import log_action
            log_action(logged_out_user, 'user.logout', logged_out_user)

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
                'User:       %s\n'
                'Role:       %s\n'
                'Accept URL: %s/accept-invite?token=REDACTED\n'
                '=====================================\n',
                user.email, user.role, frontend_url,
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
                'User:       %s\n'
                'Accept URL: %s/accept-invite?token=REDACTED\n'
                '=======================================\n',
                user.email, frontend_url,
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
    throttle_classes = [AuthRateThrottle]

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

        if user.is_active:
            return Response({"error": "Invitación ya aceptada."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            validate_password(data['password'], user)
        except Exception as e:
            errors = list(e.messages) if hasattr(e, 'messages') else [str(e)]
            return Response({'error': errors}, status=status.HTTP_400_BAD_REQUEST)

        user.is_active = True
        user.set_password(data['password'])
        user.save()

        refresh = RefreshToken.for_user(user)
        response = Response({'access': str(refresh.access_token)})
        _set_refresh_cookie(response, str(refresh))
        return response


# ── Password reset ────────────────────────────────────────────────────────────

class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        email = request.data.get("email", "").strip().lower()
        if not email:
            return Response({"error": "El correo es requerido."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            user = CustomUser.objects.get(email=email, is_active=True)
            token = signing.dumps(
                {"user_id": user.id, "email": user.email, "password_hash": user.password},
                key=settings.PASSWORD_RESET_TOKEN_SECRET,
                salt="password-reset",
            )
            frontend_url = getattr(settings, "FRONTEND_URL", "http://localhost:5173")
            reset_url = f"{frontend_url}/reset-password?token={token}"
            body = (
                f"Hemos recibido una solicitud para restablecer tu contraseña de ForgeFlow.\n\n"
                f"Haz clic en el enlace para continuar:\n{reset_url}\n\n"
                f"Este enlace expira en 1 hora.\n\n"
                f"Si no solicitaste esto, ignora este mensaje."
            )
            try:
                send_mail(
                    subject="Restablece tu contraseña — ForgeFlow",
                    message=body,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[user.email],
                    fail_silently=False,
                )
            except Exception as e:
                logger.error("Password reset email delivery failed for user_id=%s: %s", user.id, e)
        except CustomUser.DoesNotExist:
            pass
        return Response(
            {"detail": "Si esa cuenta existe, recibirás un enlace en tu correo."},
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        token = request.data.get("token", "")
        password = request.data.get("password", "")
        if not token or not password:
            return Response(
                {"error": "Token y contraseña son requeridos."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            payload = signing.loads(
                token,
                key=settings.PASSWORD_RESET_TOKEN_SECRET,
                salt="password-reset",
                max_age=3600,
            )
        except signing.SignatureExpired:
            return Response(
                {"error": "El enlace ha expirado. Solicita uno nuevo."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except signing.BadSignature:
            return Response({"error": "El enlace es inválido."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            user = CustomUser.objects.get(
                id=payload["user_id"], email=payload["email"], is_active=True
            )
        except CustomUser.DoesNotExist:
            return Response({"error": "El enlace es inválido."}, status=status.HTTP_400_BAD_REQUEST)
        if payload.get("password_hash") != user.password:
            return Response(
                {"error": "El enlace ya fue utilizado."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            validate_password(password, user)
        except Exception as e:
            errors = list(e.messages) if hasattr(e, "messages") else [str(e)]
            return Response({"error": errors}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(password)
        user.save(update_fields=["password"])
        from core.audit import log_action
        log_action(user, "user.password_reset", user)
        return Response(
            {"detail": "Contraseña restablecida correctamente."},
            status=status.HTTP_200_OK,
        )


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


# ── SRI taxpayer lookup proxy ─────────────────────────────────────────────────

class LookupSriView(APIView):
    permission_classes = [AllowAny]

    _SRI_URL = (
        'https://srienlinea.sri.gob.ec/sri-catastro-sujeto-servicio-internet'
        '/rest/ConsolidadoContribuyente/obtenerPorNumerosRuc'
    )

    def get(self, request):
        ruc = request.query_params.get('ruc', '').strip()
        if not ruc:
            return Response(
                {'error': 'ruc parameter is required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            sri_response = requests.get(
                f'{self._SRI_URL}?&ruc={ruc}',
                timeout=5,
            )
            sri_response.raise_for_status()
            data = sri_response.json()
        except requests.exceptions.RequestException as exc:
            logger.warning('SRI lookup failed for RUC %s: %s', ruc, exc)
            return Response({'found': False})

        if not data or not isinstance(data, list):
            return Response({'found': False})

        entry = data[0]
        contribuyente = entry.get('contribuyente') or {}
        establecimientos = entry.get('establecimientos') or []
        primer_establecimiento = establecimientos[0] if establecimientos else {}

        telefonos = primer_establecimiento.get('telefonos') or []
        telefono = telefonos[0].get('numero') if telefonos else None

        return Response({
            'found': True,
            'razon_social': contribuyente.get('razonSocial') or '',
            'nombre_comercial': contribuyente.get('nombreComercial'),
            'direccion': primer_establecimiento.get('direccionCompleta') or '',
            'telefono': telefono,
            'estado': contribuyente.get('estadoContribuyente') or '',
        })
