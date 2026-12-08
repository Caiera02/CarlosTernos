from decimal import Decimal, InvalidOperation

from django import template
from django.templatetags.static import static

register = template.Library()


@register.filter
def brl(value):
    try:
        return "R$ " + f"{Decimal(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (InvalidOperation, ValueError, TypeError):
        return "R$ 0,00"


@register.filter
def foto(produto):
    if produto.img:
        return produto.img.url
    return static(produto.imagem_demo or "loja/placeholder.svg")
