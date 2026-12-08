from django.urls import path

from . import painel, views

app_name = "loja"
urlpatterns = [
    path("", views.home, name="home"),
    path("colecao/", views.colecao, name="colecao"),
    path("produto/<slug:slug>/", views.produto, name="produto"),
    path("sacola/", views.carrinho, name="carrinho"),
    path("sacola/adicionar/<int:pk>/", views.adicionar, name="adicionar"),
    path("sacola/atualizar/", views.atualizar, name="atualizar"),
    path("sacola/cupom/", views.aplicar_cupom, name="cupom"),
    path("sacola/frete/", views.cotar_frete, name="frete"),
    path("checkout/", views.checkout, name="checkout"),
    path("pedido/<uuid:token>/", views.pedido, name="pedido"),
    path("pedido/<uuid:token>/pagar/", views.pagar, name="pagar"),
    path("webhooks/infinitepay/", views.webhook_infinitepay, name="webhook_infinitepay"),
    path("novidades/", views.newsletter, name="newsletter"),
    path("novidades/sair/<uuid:token>/", views.descadastrar, name="descadastrar"),
    path("informacoes/<slug:pagina>/", views.legal, name="legal"),
    path("painel/", painel.dashboard, name="dashboard"),
    path("painel/relatorios/", painel.relatorios, name="relatorios"),
]
