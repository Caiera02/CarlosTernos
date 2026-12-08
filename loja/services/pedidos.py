from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from loja.models import (
    Cliente,
    ConfiguracaoLoja,
    Cupom,
    ItemPedido,
    Notificacao,
    Pagamento,
    Pedido,
    Produto,
    Variacao,
    WebhookPagamento,
)

from .integracoes import InfinitePay, IntegracaoErro, centavos


def validar_cupom(codigo, subtotal, bloquear=False):
    if not codigo:
        return None
    qs = Cupom.objects.select_for_update() if bloquear else Cupom.objects
    cupom = qs.filter(codigo=codigo.upper().strip()).first()
    if not cupom or not cupom.disponivel:
        raise ValidationError("Cupom inválido, expirado ou esgotado.")
    if subtotal < cupom.minimo:
        raise ValidationError(f"Este cupom exige uma compra de R$ {cupom.minimo:.2f}.")
    if cupom.limite_uso is not None:
        reservas = cupom.pedido_set.filter(
            status=Pedido.Status.PENDENTE, reserva_ate__gt=timezone.now()
        ).count()
        if cupom.usos + reservas >= cupom.limite_uso:
            raise ValidationError("Este cupom já está reservado em outros pedidos. Tente mais tarde.")
    return cupom


def _reservar(linhas):
    # Bloqueio em ordem estável e update condicional também impedem estoque negativo.
    for linha in sorted(linhas, key=lambda i: (i["produto"].pk, i["variacao"].pk if i["variacao"] else 0)):
        produto = Produto.objects.select_for_update().get(pk=linha["produto"].pk)
        if not produto.ativo or not produto.categoria.ativa or produto.preco != linha["produto"].preco:
            raise ValidationError(
                "Um produto foi alterado. Atualize sua sacola e consulte o frete novamente."
            )
        variant = linha["variacao"]
        if variant:
            qs = Variacao.objects.filter(pk=variant.pk, produto=produto, ativa=True)
        else:
            if produto.variacoes.exists():
                raise ValidationError("Selecione a variação do produto.")
            qs = Produto.objects.filter(pk=produto.pk)
        if not qs.filter(estoque__gte=linha["quantidade"]).update(estoque=F("estoque") - linha["quantidade"]):
            raise ValidationError(f"{produto.titulo}: a quantidade solicitada não está mais disponível.")


def criar_pedido(linhas, dados, frete, codigo_cupom, chave):
    anterior = Pedido.objects.filter(chave_checkout=chave).first()
    if anterior:
        return anterior
    subtotal = sum((i["total"] for i in linhas), Decimal("0.00"))
    try:
        with transaction.atomic():
            cupom = validar_cupom(codigo_cupom, subtotal, bloquear=True)
            desconto = cupom.desconto(subtotal) if cupom else Decimal("0.00")
            total = subtotal - desconto + Decimal(frete["preco"])
            if total < 1:
                raise ValidationError("O valor mínimo do pedido é R$ 1,00. Revise o cupom aplicado.")
            _reservar(linhas)
            # O checkout de visitante não sobrescreve o cadastro de outra pessoa com o mesmo e-mail.
            cliente, _ = Cliente.objects.get_or_create(
                email=dados["email"], defaults={k: v for k, v in dados.items() if k != "email"}
            )
            pedido = Pedido.objects.create(
                chave_checkout=chave,
                cliente=cliente,
                dados_cliente=dados,
                subtotal=subtotal,
                desconto=desconto,
                frete=Decimal(frete["preco"]),
                total=total,
                cupom=cupom,
                codigo_cupom=cupom.codigo if cupom else "",
                frete_servico=frete["nome"],
                frete_cotacao=frete,
                reserva_ate=timezone.now() + timedelta(minutes=settings.RESERVA_MINUTOS),
            )
            ItemPedido.objects.bulk_create(
                [
                    ItemPedido(
                        pedido=pedido,
                        produto=i["produto"],
                        variacao=i["variacao"],
                        nome=i["produto"].titulo,
                        opcao=str(i["variacao"]) if i["variacao"] else "",
                        preco=i["produto"].preco,
                        quantidade=i["quantidade"],
                    )
                    for i in linhas
                ]
            )
            enfileirar_avisos(pedido, "pedido_criado")
            return pedido
    except IntegrityError:
        anterior = Pedido.objects.filter(chave_checkout=chave).first()
        if anterior:
            return anterior
        raise


def gerar_link(pedido_id):
    # Serializa tentativas de checkout para que cliques repetidos reutilizem o link.
    with transaction.atomic():
        pedido = Pedido.objects.select_for_update().get(pk=pedido_id)
        if pedido.status != Pedido.Status.PENDENTE or pedido.reserva_ate <= timezone.now():
            raise ValidationError(
                "A reserva deste pedido expirou. Volte à coleção para fazer uma nova compra."
            )
        if not pedido.link_pagamento:
            pedido.link_pagamento = InfinitePay().criar_link(pedido)
            pedido.save(update_fields=["link_pagamento"])
        return pedido.link_pagamento


def expirar_reservas():
    count = 0
    ids = Pedido.objects.filter(status=Pedido.Status.PENDENTE, reserva_ate__lte=timezone.now()).values_list(
        "pk", flat=True
    )
    for pk in list(ids):
        with transaction.atomic():
            p = Pedido.objects.select_for_update().get(pk=pk)
            if p.status != Pedido.Status.PENDENTE or not p.estoque_reservado:
                continue
            for item in p.itens.all().order_by("produto_id", "variacao_id"):
                model, key = (Variacao, item.variacao_id) if item.variacao_id else (Produto, item.produto_id)
                model.objects.filter(pk=key).update(estoque=F("estoque") + item.quantidade)
            p.estoque_reservado = False
            p.status = Pedido.Status.EXPIRADO
            p.save(update_fields=["estoque_reservado", "status"])
            count += 1
    return count


def enfileirar_avisos(pedido, evento, somente_gestor=False):
    config = ConfiguracaoLoja.objects.first() or ConfiguracaoLoja()
    valor = f"{pedido.total:.2f}".replace(".", ",")
    url = settings.PUBLIC_BASE_URL + pedido.get_absolute_url()
    mensagens = {
        "pedido_criado": (
            f"Olá, {pedido.dados_cliente['nome']}! Recebemos seu pedido #{pedido.numero} na {config.nome}. "
            f"Total: R$ {valor}. Aguardamos o pagamento. Acompanhe: {url}"
        ),
        "pagamento_confirmado": (
            f"Olá, {pedido.dados_cliente['nome']}! O pagamento do pedido #{pedido.numero} "
            f"foi confirmado na {config.nome}. Acompanhe sua compra: {url}"
        ),
        "pedido_enviado": (
            f"Seu pedido #{pedido.numero} foi enviado! Rastreio: {pedido.rastreio or 'consulte a loja'}. {url}"
        ),
    }
    if not somente_gestor:
        Notificacao.objects.get_or_create(
            pedido=pedido,
            evento=evento,
            publico="cliente",
            defaults={
                "destinatario": pedido.dados_cliente["telefone"],
                "mensagem": mensagens.get(evento, f"Atualização: {url}"),
            },
        )
    # Mesmo sem número cadastrado, a pendência fica visível para configuração e reenvio.
    Notificacao.objects.get_or_create(
        pedido=pedido,
        evento=evento,
        publico="gestor",
        defaults={
            "destinatario": config.whatsapp_gestor,
            "mensagem": f"{config.nome} · {evento.replace('_', ' ')} · Pedido #{pedido.numero} · R$ {valor}. "
            f"{settings.PUBLIC_BASE_URL}/admin/loja/pedido/{pedido.pk}/change/",
        },
    )


def enfileirar_pagamento(pedido, transaction_nsu, invoice_slug):
    if not all(isinstance(v, str) and 1 <= len(v) <= 120 for v in (transaction_nsu, invoice_slug)):
        raise ValidationError("Identificadores de pagamento inválidos.")
    evento, _ = WebhookPagamento.objects.get_or_create(
        pedido=pedido, transaction_nsu=transaction_nsu, invoice_slug=invoice_slug
    )
    return evento


def _inteiro(data, key):
    value = data.get(key)
    if isinstance(value, bool) or not str(value).isdigit():
        raise IntegracaoErro("Resposta de pagamento inválida.")
    return int(value)


def processar_pagamento(evento_id):
    evento = WebhookPagamento.objects.get(pk=evento_id)
    if evento.processado_em:
        return
    response = InfinitePay().verificar(evento.pedido_id, evento.transaction_nsu, evento.invoice_slug)
    if response.get("success") is not True or response.get("paid") is not True:
        raise IntegracaoErro("Pagamento ainda não confirmado pela InfinitePay.")
    amount, paid_amount = _inteiro(response, "amount"), _inteiro(response, "paid_amount")
    installments = _inteiro(response, "installments")
    if amount != centavos(evento.pedido.total) or paid_amount < amount or not 1 <= installments <= 12:
        raise IntegracaoErro("Os valores confirmados não correspondem ao pedido. Revisão necessária.")
    if response.get("capture_method") not in ("pix", "credit_card"):
        raise IntegracaoErro("Método de pagamento não reconhecido.")
    with transaction.atomic():
        pedido = Pedido.objects.select_for_update().get(pk=evento.pedido_id)
        cupom = (
            Cupom.objects.select_for_update().filter(pk=pedido.cupom_id).first() if pedido.cupom_id else None
        )
        existente = Pagamento.objects.filter(transaction_nsu=evento.transaction_nsu).first()
        if existente and existente.pedido_id != pedido.pk:
            raise IntegracaoErro("Esta transação já pertence a outro pedido.")
        if not existente:
            Pagamento.objects.create(
                pedido=pedido,
                transaction_nsu=evento.transaction_nsu,
                invoice_slug=evento.invoice_slug,
                valor=Decimal(amount) / 100,
                valor_pago=Decimal(paid_amount) / 100,
                metodo=response["capture_method"],
                parcelas=installments,
                resposta_verificada={
                    k: response[k]
                    for k in ("success", "paid", "amount", "paid_amount", "installments", "capture_method")
                },
            )
        if pedido.pago_em is None:
            if not pedido.estoque_reservado:
                linhas = [
                    {"produto": i.produto, "variacao": i.variacao, "quantidade": i.quantidade}
                    for i in pedido.itens.select_related("produto", "variacao")
                ]
                try:
                    with transaction.atomic():
                        _reservar(linhas)
                    pedido.estoque_reservado = True
                except ValidationError:
                    pedido.status = Pedido.Status.REVISAO
                    enfileirar_avisos(pedido, "pagamento_revisao", somente_gestor=True)
            if pedido.estoque_reservado:
                pedido.status = Pedido.Status.PAGO
            pedido.pago_em = timezone.now()
            pedido.save(update_fields=["status", "pago_em", "estoque_reservado"])
            if cupom:
                Cupom.objects.filter(pk=cupom.pk).update(usos=F("usos") + 1)
            enfileirar_avisos(pedido, "pagamento_confirmado")
        elif not existente:
            enfileirar_avisos(pedido, "pagamento_duplicado", somente_gestor=True)
        WebhookPagamento.objects.filter(pk=evento.pk).update(processado_em=timezone.now(), ultimo_erro="")
