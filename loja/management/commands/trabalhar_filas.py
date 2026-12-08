import logging
import time

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections

logger = logging.getLogger("loja")


class Command(BaseCommand):
    help = "Worker permanente de pagamentos e WhatsApp. Usa o mesmo banco da aplicação."

    def handle(self, *args, **options):
        while True:
            close_old_connections()
            try:
                call_command("processar_filas")
            except Exception:
                # O processo continua e a operação permanece no banco para nova tentativa.
                logger.exception("Falha ao processar a fila da loja.")
            time.sleep(30)
