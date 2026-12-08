from django.conf import settings
from django.db.models.signals import pre_save
from django.dispatch import receiver

from produtos.models import Sapato, Terno


@receiver(pre_save, sender=Sapato)
@receiver(pre_save, sender=Terno)
def descricao_opcional(sender, instance, **kwargs):
    if settings.ENABLE_LEGACY_AI and not instance.descricao:
        from geminiAi.client import get_descricao, get_descricao_ternos

        instance.descricao = (
            get_descricao(instance.titulo, instance.cor)
            if sender is Sapato
            else get_descricao_ternos(instance.titulo)
        )
