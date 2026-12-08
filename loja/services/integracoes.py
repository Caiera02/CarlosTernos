"""Clientes HTTP: credenciais nunca são enviadas ao navegador."""

from datetime import timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

import requests
from django.conf import settings


class IntegracaoErro(Exception):
    pass


def post_json(url, payload, headers=None):
    try:
        response = requests.post(url, json=payload, headers=headers or {}, timeout=(4, 15))
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        # Não propagar headers, tokens ou corpos que contenham dados pessoais.
        raise IntegracaoErro("O serviço está indisponível. Tente novamente em instantes.") from exc


def centavos(valor):
    return int((Decimal(valor) * 100).quantize(Decimal("1")))


class InfinitePay:
    base_url = "https://api.checkout.infinitepay.io"

    def __init__(self):
        if not settings.INFINITEPAY_HANDLE:
            raise IntegracaoErro("O pagamento está sendo configurado. Fale com a loja pelo WhatsApp.")
        self.headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if settings.INFINITEPAY_API_KEY:
            self.headers["X-Api-Key"] = settings.INFINITEPAY_API_KEY

    def criar_link(self, pedido):
        dados = pedido.dados_cliente
        # O desconto é aplicado ao subtotal inteiro, sem arredondar preços por unidade.
        mercadorias = pedido.subtotal - pedido.desconto
        items = []
        if mercadorias > 0:
            descriptions = ", ".join(f"{i.quantidade}x {i.nome} ({i.opcao})" for i in pedido.itens.all())
            items.append(
                {
                    "quantity": 1,
                    "price": centavos(mercadorias),
                    "description": f"Pedido #{pedido.numero}: {descriptions}"[:500],
                }
            )
        if pedido.frete > 0:
            items.append(
                {
                    "quantity": 1,
                    "price": centavos(pedido.frete),
                    "description": f"Frete · {pedido.frete_servico}",
                }
            )
        payload = {
            "handle": settings.INFINITEPAY_HANDLE,
            "order_nsu": str(pedido.pk),
            "items": items,
            "redirect_url": settings.PUBLIC_BASE_URL + pedido.get_absolute_url(),
            "webhook_url": settings.PUBLIC_BASE_URL + "/webhooks/infinitepay/",
            "customer": {
                "name": dados["nome"],
                "email": dados["email"],
                "phone_number": "+" + dados["telefone"].lstrip("+"),
            },
            "address": {
                "cep": dados["cep"],
                "street": dados["rua"],
                "number": dados["numero"],
                "neighborhood": dados["bairro"],
                "city": dados["cidade"],
                "state": dados["estado"],
                "complement": dados.get("complemento", ""),
            },
        }
        if settings.INFINITEPAY_API_KEY:
            payload["options"] = {
                "single_payment": True,
                "valid_until": pedido.reserva_ate.astimezone(dt_timezone.utc).isoformat(),
            }
        response = post_json(self.base_url + "/links", payload, self.headers)
        url = response.get("url", "") if isinstance(response, dict) else ""
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not (
            parsed.hostname == "infinitepay.io" or (parsed.hostname or "").endswith(".infinitepay.io")
        ):
            raise IntegracaoErro("O provedor não retornou um link de pagamento válido.")
        return url

    def verificar(self, order_nsu, transaction_nsu, slug):
        response = post_json(
            self.base_url + "/payment_check",
            {
                "handle": settings.INFINITEPAY_HANDLE,
                "order_nsu": str(order_nsu),
                "transaction_nsu": transaction_nsu,
                "slug": slug,
            },
            self.headers,
        )
        if not isinstance(response, dict):
            raise IntegracaoErro("Resposta de pagamento inválida.")
        return response


class MelhorEnvio:
    def cotar(self, linhas, cep, config):
        if not settings.MELHOR_ENVIO_TOKEN or not config.cep_origem or not settings.MELHOR_ENVIO_USER_AGENT:
            raise IntegracaoErro("O frete está sendo configurado. Fale com a loja para consultar a entrega.")
        base = (
            "https://sandbox.melhorenvio.com.br"
            if settings.MELHOR_ENVIO_SANDBOX
            else "https://melhorenvio.com.br"
        )
        payload = {
            "from": {"postal_code": config.cep_origem},
            "to": {"postal_code": cep},
            "products": [
                {
                    "id": linha["chave"],
                    "width": linha["produto"].largura,
                    "height": linha["produto"].altura,
                    "length": linha["produto"].comprimento,
                    "weight": float(linha["produto"].peso),
                    "insurance_value": float(linha["produto"].preco),
                    "quantity": linha["quantidade"],
                }
                for linha in linhas
            ],
            "options": {"receipt": False, "own_hand": False},
        }
        response = post_json(
            base + "/api/v2/me/shipment/calculate",
            payload,
            {
                "Authorization": "Bearer " + settings.MELHOR_ENVIO_TOKEN,
                "User-Agent": settings.MELHOR_ENVIO_USER_AGENT,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        if not isinstance(response, list):
            raise IntegracaoErro("Não foi possível consultar as opções de entrega.")
        options = []
        for item in response:
            if not isinstance(item, dict) or item.get("error"):
                continue
            try:
                price = Decimal(str(item.get("custom_price", item.get("price"))))
                days = int(item.get("custom_delivery_time", item.get("delivery_time", 0)))
                if not price.is_finite() or price < 0 or days < 0:
                    continue
                options.append(
                    {
                        "id": str(item["id"]),
                        "nome": f"{item.get('company', {}).get('name', '')} {item['name']}".strip(),
                        "preco": str(price.quantize(Decimal("0.01"))),
                        "prazo": days,
                        "dados": item,
                    }
                )
            except (InvalidOperation, ValueError, TypeError, KeyError):
                continue
        if not options:
            raise IntegracaoErro("Nenhuma entrega disponível para este CEP. Entre em contato com a loja.")
        return sorted(options, key=lambda x: Decimal(x["preco"]))


class DAPI:
    def enviar(self, telefone, mensagem):
        if not settings.DAPI_TOKEN or not settings.DAPI_INSTANCE_ID:
            raise IntegracaoErro("Configure DAPI_TOKEN e DAPI_INSTANCE_ID para enviar os avisos.")
        # Endpoint e campos conforme a documentação oficial da D-API.
        response = post_json(
            "https://api.d-api.cloud/api/v1/messages/send/text",
            {"sessionId": settings.DAPI_INSTANCE_ID, "to": telefone.lstrip("+"), "text": mensagem},
            {"Authorization": settings.DAPI_TOKEN, "Content-Type": "application/json"},
        )

        if not isinstance(response, dict) or response.get("success") is False:
            raise IntegracaoErro("A D-API não confirmou o envio da mensagem.")
        return response
