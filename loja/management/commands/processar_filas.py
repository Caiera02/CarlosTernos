from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from loja.models import Notificacao, WebhookPagamento
from loja.services.integracoes import DAPI, IntegracaoErro
from loja.services.pedidos import expirar_reservas, processar_pagamento


class Command(BaseCommand):
    help = "Confirma pagamentos, expira reservas e envia avisos pendentes. Execute a cada minuto."

    def handle(self, *args, **options):
        # Processa pagamentos antes de liberar reservas vencidas.
        for pk in list(
            WebhookPagamento.objects.filter(
                processado_em=None, tentativas__lt=12, proxima_tentativa__lte=timezone.now()
            ).values_list("pk", flat=True)[:100]
        ):
            with transaction.atomic():
                event = WebhookPagamento.objects.select_for_update().get(pk=pk)
                if event.processado_em or event.proxima_tentativa > timezone.now():
                    continue
                event.tentativas += 1
                try:
                    processar_pagamento(event.pk)
                    event.refresh_from_db(fields=["processado_em"])
                    event.ultimo_erro = ""
                except IntegracaoErro as exc:
                    event.ultimo_erro = str(exc)[:250]
                event.proxima_tentativa = timezone.now() + timedelta(minutes=min(2**event.tentativas, 60))
                event.save(update_fields=["tentativas", "ultimo_erro", "proxima_tentativa"])
        expirados = expirar_reservas()
        enviados = 0
        for pk in list(
            Notificacao.objects.filter(
                enviada_em=None, tentativas__lt=10, proxima_tentativa__lte=timezone.now()
            ).values_list("pk", flat=True)[:100]
        ):
            with transaction.atomic():
                aviso = Notificacao.objects.select_for_update().get(pk=pk)
                if aviso.enviada_em or aviso.proxima_tentativa > timezone.now():
                    continue
                aviso.tentativas += 1
                try:
                    if not aviso.destinatario:
                        raise IntegracaoErro("Cadastre o WhatsApp do gestor e recoloque este aviso na fila.")
                    DAPI().enviar(aviso.destinatario, aviso.mensagem)
                    aviso.enviada_em = timezone.now()
                    aviso.ultimo_erro = ""
                    enviados += 1
                except IntegracaoErro as exc:
                    aviso.ultimo_erro = str(exc)[:250]
                aviso.proxima_tentativa = timezone.now() + timedelta(minutes=min(2**aviso.tentativas, 60))
                aviso.save(update_fields=["tentativas", "enviada_em", "ultimo_erro", "proxima_tentativa"])
        self.stdout.write(f"Reservas expiradas: {expirados}. Avisos enviados: {enviados}.")
