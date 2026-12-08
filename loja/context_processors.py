from .models import Categoria, ConfiguracaoLoja


def vitrine(request):
    config = ConfiguracaoLoja.objects.first() or ConfiguracaoLoja()
    cart = request.session.get("carrinho", {})
    return {
        "config_loja": config,
        "categorias_menu": Categoria.objects.filter(ativa=True),
        "sacola_quantidade": sum(i.get("quantidade", 0) for i in cart.values()),
    }
