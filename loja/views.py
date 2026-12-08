import json
import re
import time
import uuid

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .forms import CheckoutForm, NewsletterForm
from .models import Assinante, Campanha, ConfiguracaoLoja, Destaque, Pedido, Produto
from .services.carrinho import Carrinho
from .services.integracoes import IntegracaoErro, MelhorEnvio
from .services.pedidos import (
    criar_pedido,
    enfileirar_pagamento,
    gerar_link,
    processar_pagamento,
    validar_cupom,
)


def produtos_ativos():
    return (
        Produto.objects.filter(ativo=True, categoria__ativa=True)
        .select_related("categoria")
        .prefetch_related("variacoes")
    )


def home(request):
    now = timezone.now()
    campanhas = (
        Campanha.objects.filter(ativa=True, inicio__lte=now)
        .filter(Q(fim__isnull=True) | Q(fim__gt=now))
        .select_related("cupom")
    )
    campanhas = [c for c in campanhas if not c.cupom or c.cupom.disponivel]
    return render(
        request,
        "loja/home.html",
        {
            "produtos": produtos_ativos().filter(destaque=True)[:8],
            "hero": Destaque.objects.filter(ativo=True).first(),
            "destaques": Destaque.objects.filter(ativo=True)[1:4],
            "campanhas": campanhas,
            "campanha_popup": next((c for c in campanhas if c.exibir_popup), None),
        },
    )


def colecao(request):
    qs = produtos_ativos()
    categoria = request.GET.get("categoria", "")
    busca = request.GET.get("q", "").strip()[:150]
    if categoria:
        qs = qs.filter(categoria__slug=categoria)
    if busca:
        qs = qs.filter(Q(titulo__icontains=busca) | Q(descricao__icontains=busca))
    ordem = request.GET.get("ordem", "")
    qs = qs.order_by(
        {"menor": "preco", "maior": "-preco", "novidades": "-criado_em"}.get(ordem, "-destaque"), "-id"
    )
    return render(
        request,
        "loja/colecao.html",
        {
            "pagina": Paginator(qs, 12).get_page(request.GET.get("pagina")),
            "categoria_atual": categoria,
            "busca": busca,
            "ordem": ordem,
        },
    )


def produto(request, slug):
    p = get_object_or_404(produtos_ativos(), slug=slug)
    return render(
        request,
        "loja/produto.html",
        {
            "produto": p,
            "variacoes": [v for v in p.variacoes.all() if v.ativa],
            "relacionados": produtos_ativos().filter(categoria=p.categoria).exclude(pk=p.pk)[:4],
        },
    )


@require_POST
def adicionar(request, pk):
    p = get_object_or_404(produtos_ativos(), pk=pk)
    try:
        qty = int(request.POST.get("quantidade", 1))
        Carrinho(request.session).adicionar(p, request.POST.get("variacao") or None, qty)
        messages.success(request, "Uma ótima escolha. A peça foi adicionada à sua sacola.")
    except (ValueError, ValidationError) as exc:
        messages.error(
            request, "; ".join(exc.messages) if isinstance(exc, ValidationError) else "Quantidade inválida."
        )
        return redirect(p)
    return redirect("loja:carrinho")


@require_POST
def atualizar(request):
    cart = Carrinho(request.session)
    key = request.POST.get("chave", "")
    item = cart.dados.get(key)
    if item:
        if request.POST.get("acao") == "remover":
            cart.remover(key)
        else:
            try:
                p = get_object_or_404(Produto.objects.prefetch_related("variacoes"), pk=item["produto"])
                cart.adicionar(p, item["variacao"], int(request.POST.get("quantidade", 1)), substituir=True)
            except (ValueError, ValidationError) as exc:
                messages.error(
                    request,
                    "; ".join(exc.messages) if isinstance(exc, ValidationError) else "Quantidade inválida.",
                )
    return redirect("loja:carrinho")


@never_cache
def carrinho(request):
    cart = Carrinho(request.session)
    linhas = cart.linhas()
    subtotal = cart.subtotal(linhas)
    cupom, desconto = None, 0
    try:
        cupom = validar_cupom(request.session.get("cupom"), subtotal)
        desconto = cupom.desconto(subtotal) if cupom else 0
    except ValidationError as exc:
        request.session.pop("cupom", None)
        messages.info(request, "; ".join(exc.messages))
    return render(
        request,
        "loja/carrinho.html",
        {
            "linhas": linhas,
            "subtotal": subtotal,
            "cupom": cupom,
            "desconto": desconto,
            "total_produtos": subtotal - desconto,
            "cotacao": request.session.get("cotacao"),
        },
    )


@require_POST
def aplicar_cupom(request):
    codigo = request.POST.get("codigo", "").upper().strip()[:32]
    cart = Carrinho(request.session)
    if not codigo:
        request.session.pop("cupom", None)
    else:
        try:
            validar_cupom(codigo, cart.subtotal(cart.linhas(validar=True)))
            request.session["cupom"] = codigo
            messages.success(request, "Cupom aplicado à sua sacola.")
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
            return redirect("loja:carrinho")
    request.session.pop("checkout_nonce", None)
    request.session.pop("pedido_checkout", None)
    return redirect("loja:carrinho")


@require_POST
def cotar_frete(request):
    cart = Carrinho(request.session)
    try:
        cep = re.sub(r"[-\s]", "", request.POST.get("cep", ""))
        if not re.fullmatch(r"\d{8}", cep):
            raise ValidationError("Informe um CEP válido com 8 números.")
        config = ConfiguracaoLoja.objects.first() or ConfiguracaoLoja()
        linhas = cart.linhas(validar=True)
        options = MelhorEnvio().cotar(linhas, cep, config)
        request.session["cotacao"] = {
            "cep": cep,
            "opcoes": options,
            "criada": time.time(),
            "fingerprint": cart.fingerprint(linhas, cep, config.cep_origem),
        }
        messages.success(request, "Frete calculado. Escolha a entrega ao finalizar sua compra.")
    except (ValidationError, IntegracaoErro) as exc:
        request.session.pop("cotacao", None)
        messages.error(request, "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc))
    return redirect("loja:carrinho")


@never_cache
def checkout(request):
    cart = Carrinho(request.session)
    # Retry de um POST já recebido retorna o mesmo pedido, inclusive após limpar a sacola.
    chave = request.session.get("checkout_nonce")
    anterior = Pedido.objects.filter(chave_checkout=chave).first() if chave else None
    if anterior:
        return redirect(anterior)
    try:
        linhas = cart.linhas(validar=True)
        config = ConfiguracaoLoja.objects.first() or ConfiguracaoLoja()
        cotacao = request.session.get("cotacao", {})
        cep = cotacao.get("cep", "")
        if (
            not cotacao
            or time.time() - cotacao.get("criada", 0) > 600
            or cotacao.get("fingerprint") != cart.fingerprint(linhas, cep, config.cep_origem)
        ):
            raise ValidationError(
                "Calcule o frete na sacola antes de finalizar. A cotação vale por 10 minutos."
            )
        subtotal = cart.subtotal(linhas)
        cupom = validar_cupom(request.session.get("cupom"), subtotal)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
        return redirect("loja:carrinho")
    form = CheckoutForm(
        request.POST or None, opcoes=cotacao["opcoes"], initial={"cep": cep, "chave": cart.nonce()}
    )
    if request.method == "POST" and form.is_valid():
        if str(form.cleaned_data["chave"]) != chave:
            form.add_error(None, "Sua sacola mudou. Atualize a página antes de continuar.")
        elif form.cleaned_data["cep"] != cep:
            form.add_error("cep", "Este CEP difere da cotação. Volte à sacola e calcule novamente.")
        else:
            try:
                frete = next(o for o in cotacao["opcoes"] if o["id"] == form.cleaned_data["servico"])
                pedido = criar_pedido(
                    linhas,
                    form.dados_cliente(),
                    frete,
                    request.session.get("cupom"),
                    form.cleaned_data["chave"],
                )
                if form.cleaned_data["novidades"]:
                    inscrever(form.cleaned_data)
                # Guardar o vínculo antes da chamada de rede permite retomar após timeout.
                request.session["pedido_checkout"] = str(pedido.pk)
                request.session.save()
                try:
                    url = gerar_link(pedido.pk)
                    return redirect(url)
                except (IntegracaoErro, ValidationError) as exc:
                    messages.info(request, str(exc))
                return redirect(pedido)
            except ValidationError as exc:
                form.add_error(None, exc)
    desconto = cupom.desconto(subtotal) if cupom else 0
    return render(
        request,
        "loja/checkout.html",
        {
            "form": form,
            "linhas": linhas,
            "subtotal": subtotal,
            "desconto": desconto,
            "opcoes": cotacao["opcoes"],
            "total_produtos": subtotal - desconto,
        },
    )


@never_cache
def pedido(request, token):
    p = get_object_or_404(Pedido.objects.prefetch_related("itens"), token=token)
    if request.GET.get("transaction_nsu") and request.GET.get("slug"):
        if request.GET.get("order_nsu") != str(p.pk):
            messages.error(request, "O retorno de pagamento não corresponde a este pedido.")
        else:
            try:
                evento = enfileirar_pagamento(p, request.GET["transaction_nsu"], request.GET["slug"])
                processar_pagamento(evento.pk)
                p.refresh_from_db()
            except (ValidationError, IntegracaoErro):
                messages.info(
                    request, "Estamos confirmando seu pagamento. A confirmação aparecerá aqui em instantes."
                )
        return redirect(p)
    if (
        p.pago_em
        and request.session.get("pedido_checkout") == str(p.pk)
        and request.session.get("checkout_nonce") == str(p.chave_checkout)
    ):
        Carrinho(request.session).limpar()
        request.session.pop("pedido_checkout", None)
    response = render(
        request,
        "loja/pedido.html",
        {"pedido": p, "pode_pagar": p.status == Pedido.Status.PENDENTE and p.reserva_ate > timezone.now()},
    )
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_POST
def pagar(request, token):
    p = get_object_or_404(Pedido, token=token)
    try:
        return redirect(gerar_link(p.pk))
    except (IntegracaoErro, ValidationError) as exc:
        messages.error(request, str(exc))
        return redirect(p)


@csrf_exempt
@require_POST
def webhook_infinitepay(request):
    # A API não assina webhooks. Apenas enfileira referências; o worker verifica na API oficial.
    try:
        if len(request.body) > 64 * 1024:
            return JsonResponse({"error": "Payload muito grande."}, status=413)
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError
        pk = uuid.UUID(data.get("order_nsu", ""))
        p = Pedido.objects.filter(pk=pk).first()
        if p is None:
            raise ValueError
        enfileirar_pagamento(p, data.get("transaction_nsu"), data.get("invoice_slug"))
    except (ValueError, TypeError, AttributeError, ValidationError):
        return JsonResponse({"error": "Evento inválido."}, status=400)
    return JsonResponse({"success": True})


def inscrever(dados):
    Assinante.objects.update_or_create(
        email=dados["email"],
        defaults={
            "nome": dados.get("nome", ""),
            "telefone": dados.get("telefone", ""),
            "consentimento": True,
            "ativo": True,
            "consentido_em": timezone.now(),
        },
    )


@require_POST
def newsletter(request):
    form = NewsletterForm(request.POST)
    ok = form.is_valid()
    if ok:
        inscrever(form.cleaned_data)
    if request.headers.get("Accept") == "application/json":
        return JsonResponse(
            {
                "ok": ok,
                "mensagem": "Você está na lista. Bem-vinda à Hellengace!"
                if ok
                else "Confira seu e-mail, telefone e aceite o recebimento das novidades.",
            },
            status=200 if ok else 400,
        )
    if ok:
        messages.success(request, "Você está na lista. Bem-vinda à Hellengace!")
    else:
        messages.error(request, "Confira seu e-mail e aceite o recebimento das novidades.")
    return redirect("loja:home")


def descadastrar(request, token):
    assinante = get_object_or_404(Assinante, token=token)
    if request.method == "POST":
        assinante.ativo = False
        assinante.save(update_fields=["ativo"])
        messages.success(request, "Seu cadastro foi retirado da lista de novidades.")
        return redirect("loja:home")
    return render(request, "loja/legal.html", {"titulo": "Sair da lista de novidades", "descadastro": True})


def legal(request, pagina):
    if pagina not in ("privacidade", "termos"):
        return redirect("loja:home")
    return render(
        request,
        "loja/legal.html",
        {"titulo": "Privacidade" if pagina == "privacidade" else "Termos de compra", "pagina_legal": pagina},
    )
