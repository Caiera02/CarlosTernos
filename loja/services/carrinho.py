import hashlib
import json
import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError

from loja.models import Produto


class Carrinho:
    def __init__(self, session):
        self.session = session
        self.dados = session.get("carrinho", {})

    def invalidar_checkout(self):
        self.session.pop("cotacao", None)
        self.session.pop("checkout_nonce", None)
        self.session.pop("pedido_checkout", None)
        self.session.modified = True

    def adicionar(self, produto, variacao_id=None, quantidade=1, substituir=False):
        if not produto.ativo or not produto.categoria.ativa:
            raise ValidationError("Este produto não está disponível.")
        variants = list(produto.variacoes.all())
        variant = next((v for v in variants if str(v.pk) == str(variacao_id) and v.ativa), None)
        if variants and not variant:
            raise ValidationError("Selecione o tamanho e a cor.")
        if variacao_id and not variant:
            raise ValidationError("Variação inválida.")
        key = f"{produto.pk}:{variant.pk if variant else 0}"
        qty = quantidade if substituir else quantidade + self.dados.get(key, {}).get("quantidade", 0)
        if not isinstance(qty, int) or qty < 1 or qty > 99:
            raise ValidationError("A quantidade deve estar entre 1 e 99.")
        if qty > (variant.estoque if variant else produto.estoque):
            raise ValidationError("Quantidade indisponível no estoque.")
        self.dados[key] = {
            "produto": produto.pk,
            "variacao": variant.pk if variant else None,
            "quantidade": qty,
        }
        self.salvar()

    def remover(self, key):
        self.dados.pop(key, None)
        self.salvar()

    def salvar(self):
        self.session["carrinho"] = self.dados
        self.invalidar_checkout()

    def limpar(self):
        self.dados = {}
        self.salvar()
        self.session.pop("cupom", None)

    def linhas(self, validar=False):
        produtos = {
            p.pk: p
            for p in Produto.objects.filter(pk__in=[i["produto"] for i in self.dados.values()])
            .select_related("categoria")
            .prefetch_related("variacoes")
        }
        linhas = []
        for key, item in self.dados.items():
            p = produtos.get(item["produto"])
            if not p:
                if validar:
                    raise ValidationError("Um produto foi removido. Atualize sua sacola.")
                continue
            variants = list(p.variacoes.all())
            v = next((v for v in variants if v.pk == item["variacao"]), None)
            disponivel = (
                p.ativo
                and p.categoria.ativa
                and (not variants or (v and v.ativa))
                and item["quantidade"] <= (v.estoque if v else p.estoque)
            )
            if validar and not disponivel:
                raise ValidationError(f"{p.titulo}: estoque insuficiente ou produto indisponível.")
            linhas.append(
                {
                    "chave": key,
                    "produto": p,
                    "variacao": v,
                    "quantidade": item["quantidade"],
                    "total": p.preco * item["quantidade"],
                    "disponivel": bool(disponivel),
                }
            )
        if validar and not linhas:
            raise ValidationError("Sua sacola está vazia.")
        return linhas

    @staticmethod
    def subtotal(linhas):
        return sum((i["total"] for i in linhas), Decimal("0.00"))

    @staticmethod
    def fingerprint(linhas, cep, origem):
        data = [
            [
                i["chave"],
                i["quantidade"],
                str(i["produto"].preco),
                str(i["produto"].peso),
                i["produto"].altura,
                i["produto"].largura,
                i["produto"].comprimento,
            ]
            for i in linhas
        ]
        return hashlib.sha256(json.dumps([data, cep, origem], sort_keys=True).encode()).hexdigest()

    def nonce(self):
        if "checkout_nonce" not in self.session:
            self.session["checkout_nonce"] = str(uuid.uuid4())
        return self.session["checkout_nonce"]
