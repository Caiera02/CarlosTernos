from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import (
    Assinante,
    Campanha,
    Categoria,
    Cliente,
    ConfiguracaoLoja,
    Cupom,
    Destaque,
    ItemPedido,
    Notificacao,
    Pagamento,
    Pedido,
    Produto,
    Variacao,
    WebhookPagamento,
)
from .services.pedidos import enfileirar_avisos


@admin.register(ConfiguracaoLoja)
class ConfiguracaoAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not ConfiguracaoLoja.objects.exists() and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ["nome", "ativa", "ordem"]
    prepopulated_fields = {"slug": ["nome"]}


class VariacaoInline(admin.TabularInline):
    model = Variacao
    extra = 1


@admin.register(Produto)
class ProdutoAdmin(admin.ModelAdmin):
    list_display = ["titulo", "categoria", "preco", "estoque_atual", "ativo", "destaque"]
    list_filter = ["ativo", "destaque", "categoria"]
    search_fields = ["titulo", "descricao", "variacoes__sku"]
    prepopulated_fields = {"slug": ["titulo"]}
    inlines = [VariacaoInline]
    fieldsets = [
        (
            "Produto",
            {"fields": ["titulo", "slug", "categoria", "descricao", "composicao", "preco", "preco_anterior"]},
        ),
        ("Estoque e vitrine", {"fields": ["estoque", "ativo", "destaque", "etiqueta"]}),
        ("Quatro fotos", {"fields": ["img", "img2", "img3", "img4"]}),
        ("Pacote para cálculo de frete", {"fields": ["peso", "altura", "largura", "comprimento"]}),
    ]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("variacoes")

    @admin.display(description="Estoque disponível")
    def estoque_atual(self, obj):
        return obj.estoque_disponivel


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ["nome", "email", "telefone", "tamanho", "cor_preferencia", "cidade"]
    search_fields = ["nome", "email", "telefone"]
    list_filter = ["estado", "tamanho"]
    readonly_fields = ["criado_em"]


@admin.register(Cupom)
class CupomAdmin(admin.ModelAdmin):
    list_display = ["codigo", "tipo", "valor", "inicio", "fim", "usos", "limite_uso", "ativo"]
    search_fields = ["codigo"]
    list_filter = ["ativo", "tipo"]
    readonly_fields = ["usos"]


@admin.register(Campanha)
class CampanhaAdmin(admin.ModelAdmin):
    list_display = ["nome", "inicio", "fim", "cupom", "ativa", "exibir_popup"]
    list_filter = ["ativa"]


@admin.register(Destaque)
class DestaqueAdmin(admin.ModelAdmin):
    list_display = ["titulo", "ativo", "ordem"]


@admin.register(Assinante)
class AssinanteAdmin(admin.ModelAdmin):
    list_display = ["email", "nome", "telefone", "ativo", "consentido_em"]
    list_filter = ["ativo", "consentimento"]
    search_fields = ["nome", "email", "telefone"]
    readonly_fields = ["token", "criado_em", "consentido_em"]


class SomenteLeituraAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]


class ItemPedidoInline(admin.TabularInline):
    model = ItemPedido
    extra = 0
    can_delete = False
    readonly_fields = ["produto", "variacao", "nome", "opcao", "preco", "quantidade"]

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Pedido)
class PedidoAdmin(SomenteLeituraAdmin):
    list_display = ["numero", "cliente", "status", "total", "criado_em", "pago_em"]
    list_filter = ["status", "criado_em", "pago_em"]
    search_fields = ["cliente__nome", "cliente__email", "id", "rastreio"]
    inlines = [ItemPedidoInline]
    actions = ["marcar_enviado", "marcar_entregue", "resolver_estoque"]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields if f.name != "rastreio"]

    @admin.action(description="Marcar pedidos pagos como enviados", permissions=["change"])
    def marcar_enviado(self, request, queryset):
        count = 0
        for pk in queryset.values_list("pk", flat=True):
            with transaction.atomic():
                p = Pedido.objects.select_for_update().get(pk=pk)
                if p.status != Pedido.Status.PAGO or not p.rastreio:
                    continue
                p.status = Pedido.Status.ENVIADO
                p.save(update_fields=["status"])
                enfileirar_avisos(p, "pedido_enviado")
                count += 1
        self.message_user(
            request, f"{count} pedido(s) enviado(s). É necessário pagamento confirmado e código de rastreio."
        )

    @admin.action(description="Marcar pedidos enviados como entregues", permissions=["change"])
    def marcar_entregue(self, request, queryset):
        count = queryset.filter(status=Pedido.Status.ENVIADO).update(status=Pedido.Status.ENTREGUE)
        self.message_user(request, f"{count} pedido(s) entregue(s).")

    @admin.action(description="Reservar estoque reposto para pagamentos em revisão", permissions=["change"])
    def resolver_estoque(self, request, queryset):
        from django.core.exceptions import ValidationError

        from .services.pedidos import _reservar

        for pk in queryset.filter(status=Pedido.Status.REVISAO).values_list("pk", flat=True):
            try:
                with transaction.atomic():
                    p = Pedido.objects.select_for_update().get(pk=pk)
                    if p.status != Pedido.Status.REVISAO or p.estoque_reservado:
                        continue
                    _reservar(
                        [
                            {"produto": i.produto, "variacao": i.variacao, "quantidade": i.quantidade}
                            for i in p.itens.select_related("produto", "variacao")
                        ]
                    )
                    p.estoque_reservado = True
                    p.status = Pedido.Status.PAGO
                    p.save(update_fields=["estoque_reservado", "status"])
            except ValidationError as exc:
                self.message_user(request, str(exc), level=messages.ERROR)


@admin.register(Pagamento)
class PagamentoAdmin(SomenteLeituraAdmin):
    list_display = ["pedido", "transaction_nsu", "valor", "valor_pago", "metodo", "criado_em"]
    search_fields = ["transaction_nsu", "pedido__id"]
    list_filter = ["metodo", "criado_em"]


@admin.register(Notificacao)
class NotificacaoAdmin(SomenteLeituraAdmin):
    list_display = ["pedido", "evento", "publico", "destinatario", "tentativas", "enviada_em", "ultimo_erro"]
    list_filter = ["publico", "evento", "enviada_em"]
    actions = ["tentar_novamente"]

    @admin.action(description="Recolocar avisos pendentes na fila", permissions=["change"])
    def tentar_novamente(self, request, queryset):
        config = ConfiguracaoLoja.objects.first()
        for n in queryset.filter(enviada_em=None):
            if n.publico == "gestor" and config:
                n.destinatario = config.whatsapp_gestor
            n.tentativas = 0
            n.proxima_tentativa = timezone.now()
            n.save(update_fields=["tentativas", "proxima_tentativa", "destinatario"])


@admin.register(WebhookPagamento)
class WebhookAdmin(SomenteLeituraAdmin):
    list_display = ["pedido", "transaction_nsu", "processado_em", "tentativas", "ultimo_erro"]
    actions = ["tentar_novamente"]

    @admin.action(description="Recolocar eventos pendentes na fila", permissions=["change"])
    def tentar_novamente(self, request, queryset):
        if not request.user.has_perm("loja.change_webhookpagamento"):
            raise PermissionDenied
        queryset.filter(processado_em=None).update(tentativas=0, proxima_tentativa=timezone.now())
