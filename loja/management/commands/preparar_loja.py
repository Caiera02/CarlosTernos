from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

from loja.models import ConfiguracaoLoja


class Command(BaseCommand):
    help = "Cria a configuração e grupos iniciais sem criar usuários ou senhas."

    def handle(self, *args, **options):
        ConfiguracaoLoja.objects.get_or_create(pk=1)
        gestor, _ = Group.objects.get_or_create(name="Gestão da loja")
        gestor.permissions.add(*Permission.objects.filter(content_type__app_label="loja"))
        financeiro, _ = Group.objects.get_or_create(name="Financeiro")
        financeiro.permissions.add(
            *Permission.objects.filter(
                content_type__app_label="loja",
                codename__in=[
                    "ver_dashboard",
                    "ver_relatorios",
                    "view_pedido",
                    "view_pagamento",
                    "view_cliente",
                ],
            )
        )
        atendimento, _ = Group.objects.get_or_create(name="Atendimento")
        atendimento.permissions.add(
            *Permission.objects.filter(
                content_type__app_label="loja",
                codename__in=[
                    "view_pedido",
                    "change_pedido",
                    "view_cliente",
                    "change_cliente",
                    "add_cliente",
                    "view_produto",
                    "view_notificacao",
                ],
            )
        )
        self.stdout.write(self.style.SUCCESS("Configuração e grupos preparados. Cadastre usuários no admin."))
