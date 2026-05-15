"""
EcuadorComplianceProfile API endpoints.

GET  /api/ecuador-profile/          — returns profile for the authenticated user's company
PUT  /api/ecuador-profile/          — creates or fully replaces the profile (admin/staff only)
PATCH /api/ecuador-profile/         — partial update of an existing profile (admin/staff only)
POST /api/ecuador-profile/ruc-lookup/ — best-effort SRI prefill lookup (admin/staff only,
                                        no DB writes, uses company.ruc only)

The company field is always inferred from request.user.company.
It is never accepted from the request body.
"""
import logging

import requests
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import EcuadorComplianceProfile
from core.permissions import IsAdminOrStaff

logger = logging.getLogger(__name__)


class EcuadorComplianceProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = EcuadorComplianceProfile
        fields = [
            'sri_environment', 'nombre_comercial', 'obligado_contabilidad',
            'contribuyente_especial', 'rimpe', 'agente_retencion',
            'default_establishment', 'default_emission_point',
            'razon_social_sri', 'direccion_matriz_sri',
            'ruc_lookup_completed_at', 'verification_status',
            'profile_confirmed_at', 'created_at', 'updated_at',
        ]
        read_only_fields = [
            'razon_social_sri', 'direccion_matriz_sri', 'ruc_lookup_completed_at',
            'verification_status', 'profile_confirmed_at', 'created_at', 'updated_at',
        ]

    def validate_contribuyente_especial(self, value):
        return value.strip()


class EcuadorComplianceProfileView(APIView):

    def get_permissions(self):
        if self.request.method in ('PUT', 'PATCH'):
            return [IsAdminOrStaff()]
        return [IsAuthenticated()]

    def _get_profile(self, company):
        try:
            return EcuadorComplianceProfile.objects.get(company=company)
        except EcuadorComplianceProfile.DoesNotExist:
            return None

    def get(self, request):
        profile = self._get_profile(request.user.company)
        if profile is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(EcuadorComplianceProfileSerializer(profile).data)

    def put(self, request):
        # Upsert: get existing or create a shell instance
        profile, _created = EcuadorComplianceProfile.objects.get_or_create(
            company=request.user.company,
            defaults={'verification_status': 'unverified'},
        )
        serializer = EcuadorComplianceProfileSerializer(
            profile, data=request.data, partial=False
        )
        serializer.is_valid(raise_exception=True)
        profile = serializer.save(
            verification_status='pending_review',
            profile_confirmed_at=timezone.now(),
        )
        from core.audit import log_action
        log_action(request.user, 'ecuador_profile.updated', profile)
        return Response(EcuadorComplianceProfileSerializer(profile).data)

    def patch(self, request):
        profile = self._get_profile(request.user.company)
        if profile is None:
            return Response(
                {'error': 'Profile does not exist. Use PUT to create.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = EcuadorComplianceProfileSerializer(
            profile, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        profile = serializer.save(
            verification_status='pending_review',
            profile_confirmed_at=timezone.now(),
        )
        from core.audit import log_action
        log_action(request.user, 'ecuador_profile.updated', profile)
        return Response(EcuadorComplianceProfileSerializer(profile).data)


_NULL_PREFILL = {'prefill': None, 'source': 'error'}

_SRI_LOOKUP_URL = (
    'https://srienlinea.sri.gob.ec/movil-servicios/api/v1.0/contribuyente/valor/{ruc}'
)


class SRIRucLookupView(APIView):
    """
    POST /api/ecuador-profile/ruc-lookup/

    Best-effort SRI prefill. Uses company.ruc from the authenticated user's
    company — never from the request body. Returns HTTP 200 in all cases:
      {"prefill": {...}, "source": "sri"}  on success
      {"prefill": null,  "source": "error"} on any failure

    No DB writes. No raw SRI JSON exposed to the frontend.
    Feature is non-blocking; callers must treat "source": "error" gracefully.
    """

    permission_classes = [IsAdminOrStaff]

    def post(self, request):
        company = getattr(request.user, 'company', None)
        if not company:
            return Response(_NULL_PREFILL, status=status.HTTP_200_OK)

        ruc = getattr(company, 'ruc', None)
        if not ruc or not ruc.strip():
            return Response(_NULL_PREFILL, status=status.HTTP_200_OK)

        url = _SRI_LOOKUP_URL.format(ruc=ruc)
        try:
            resp = requests.get(
                url,
                timeout=5,
                headers={'User-Agent': 'ForgeFlow/1.0'},
            )
        except requests.RequestException as e:
            logger.warning(
                'SRI RUC lookup failed for %s*****: %s', ruc[:6], type(e).__name__
            )
            return Response(_NULL_PREFILL, status=status.HTTP_200_OK)

        if resp.status_code != 200:
            logger.warning(
                'SRI RUC lookup failed for %s*****: HTTP %s', ruc[:6], resp.status_code
            )
            return Response(_NULL_PREFILL, status=status.HTTP_200_OK)

        try:
            data = resp.json()
        except ValueError as e:
            logger.warning(
                'SRI RUC lookup failed for %s*****: %s', ruc[:6], type(e).__name__
            )
            return Response(_NULL_PREFILL, status=status.HTTP_200_OK)

        if not data:
            logger.warning(
                'SRI RUC lookup failed for %s*****: empty response body', ruc[:6]
            )
            return Response(_NULL_PREFILL, status=status.HTTP_200_OK)

        try:
            tipo = data.get('tipoContribuyente', '') or ''
            rimpe_map = {
                'RIMPE POPULAR': 'popular',
                'RIMPE EMPRENDEDOR': 'emprendedor',
            }
            prefill = {
                'razon_social_sri': data.get('razonSocial') or '',
                'nombre_comercial': data.get('nombreComercial') or '',
                'direccion_matriz_sri': data.get('direccionMatriz') or '',
                'obligado_contabilidad': (
                    'SI' if data.get('obligadoContabilidad') == 'SI' else 'NO'
                ),
                'contribuyente_especial': data.get('contribuyenteEspecial') or '',
                'agente_retencion': data.get('agenteRetencion') or '',
                'rimpe': rimpe_map.get(tipo, ''),
            }
        except (KeyError, TypeError, AttributeError) as e:
            logger.warning(
                'SRI RUC lookup failed for %s*****: %s', ruc[:6], type(e).__name__
            )
            return Response(_NULL_PREFILL, status=status.HTTP_200_OK)

        return Response({'prefill': prefill, 'source': 'sri'}, status=status.HTTP_200_OK)
