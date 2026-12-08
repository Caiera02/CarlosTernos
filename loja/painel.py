import csv
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncDate
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from .models import Cliente, Cupom, ItemPedido, Notificacao, Pedido, WebhookPagamento


def periodo(request):
    hoje = timezone.localdate()
    inicio = hoje.replace(day=1)
    fim = hoje
    try:
        inicio = datetime.strptime(request.GET.get("inicio", inicio.isoformat()), "%Y-%m-%d").date()
        fim = datetime.strptime(request.GET.get("fim", fim.isoformat()), "%Y-%m-%d").date()
        if fim < inicio or (fim - inicio).days > 366:
            raise ValueError
    except (ValueError, TypeError):
        inicio, fim = hoje.replace(day=1), hoje
    tz = timezone.get_current_timezone()
    return (
        inicio,
        fim,
        timezone.make_aware(datetime.combine(inicio, time.min), tz),
        timezone.make_aware(datetime.combine(fim + timedelta(days=1), time.min), tz),
    )


@never_cache
@login_required
@permission_required("loja.ver_dashboard", raise_exception=True)
def dashboard(request):
    inicio, fim, start, end = periodo(request)
    pagos = Pedido.objects.filter(pago_em__gte=start, pago_em__lt=end)
    valores = pagos.aggregate(receita=Sum("total"), descontos=Sum("desconto"), fretes=Sum("frete"))
    receita = valores["receita"] or Decimal("0.00")
    fretes = valores["fretes"] or Decimal("0.00")
    now = timezone.now()
    ativos = (
        Cupom.objects.filter(ativo=True, inicio__lte=now)
        .filter(Q(fim__isnull=True) | Q(fim__gt=now))
        .filter(Q(limite_uso__isnull=True) | Q(usos__lt=F("limite_uso")))
    )
    dias = list(
        pagos.annotate(dia=TruncDate("pago_em")).values("dia").annotate(total=Sum("total")).order_by("dia")
    )
    maximo = max((d["total"] for d in dias), default=1)
    for d in dias:
        d["altura"] = int(d["total"] / maximo * 100) if maximo else 0
    pendentes = Pedido.objects.filter(status=Pedido.Status.PENDENTE, reserva_ate__gt=now)
    return render(
        request,
        "loja/painel/dashboard.html",
        {
            "inicio": inicio.isoformat(),
            "fim": fim.isoformat(),
            "receita": receita,
            "vendas": pagos.count(),
            "clientes": Cliente.objects.count(),
            "cupons_ativos": ativos.count(),
            "cupons_usados": pagos.exclude(cupom=None).count(),
            "ticket": receita / pagos.count() if pagos.exists() else 0,
            "fretes": fretes,
            "mercadorias": receita - fretes,
            "descontos": valores["descontos"] or 0,
            "pendente_valor": pendentes.aggregate(total=Sum("total"))["total"] or 0,
            "pendentes": pendentes.count(),
            "dias": dias,
            "recentes": Pedido.objects.select_related("cliente").all()[:8],
            "avisos_pendentes": Notificacao.objects.filter(enviada_em=None).count(),
            "eventos_pendentes": WebhookPagamento.objects.filter(processado_em=None).count(),
            "revisoes": Pedido.objects.filter(status=Pedido.Status.REVISAO).count(),
        },
    )


def csv_seguro(value):
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else text


@never_cache
@login_required
@permission_required("loja.ver_relatorios", raise_exception=True)
def relatorios(request):
    inicio, fim, start, end = periodo(request)
    pedidos = Pedido.objects.filter(pago_em__gte=start, pago_em__lt=end).select_related("cliente")
    produtos = (
        ItemPedido.objects.filter(pedido__in=pedidos)
        .values("produto_id", "produto__titulo")
        .annotate(unidades=Sum("quantidade"), receita=Sum(F("preco") * F("quantidade")))
        .order_by("-unidades")
    )
    clientes = (
        pedidos.values("cliente_id", "cliente__nome", "cliente__email")
        .annotate(quantidade=Count("id"), total=Sum("total"))
        .order_by("-total")
    )
    tipo = request.GET.get("exportar")
    if tipo in ("vendas", "produtos", "clientes"):
        response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
        response["Content-Disposition"] = f'attachment; filename="hellengace_{tipo}_{inicio}_{fim}.csv"'
        response.write("\ufeff")
        writer = csv.writer(response, delimiter=";")
        if tipo == "vendas":
            writer.writerow(
                ["Pedido", "Cliente", "Data de pagamento", "Produtos", "Desconto", "Frete", "Total", "Status"]
            )
            rows = (
                [
                    p.numero,
                    p.dados_cliente.get("nome", ""),
                    timezone.localtime(p.pago_em).isoformat(),
                    p.subtotal,
                    p.desconto,
                    p.frete,
                    p.total,
                    p.get_status_display(),
                ]
                for p in pedidos
            )
        elif tipo == "produtos":
            writer.writerow(["Produto", "Peças vendidas", "Valor bruto antes de cupons"])
            rows = ([p["produto__titulo"], p["unidades"], p["receita"]] for p in produtos)
        else:
            writer.writerow(["Cliente", "E-mail", "Compras", "Total comprado"])
            rows = ([c["cliente__nome"], c["cliente__email"], c["quantidade"], c["total"]] for c in clientes)
        for row in rows:
            writer.writerow([csv_seguro(v) for v in row])
        return response
    return render(
        request,
        "loja/painel/relatorios.html",
        {
            "inicio": inicio.isoformat(),
            "fim": fim.isoformat(),
            "pedidos": pedidos[:100],
            "produtos": produtos[:30],
            "clientes_ranking": clientes[:30],
        },
    )
