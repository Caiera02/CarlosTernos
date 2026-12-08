from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from loja.models import Categoria, ConfiguracaoLoja, Produto, Variacao


class Command(BaseCommand):
    help = "Cria quatro produtos fictícios para demonstração local. Não cria pedidos nem pagamentos."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Os dados de demonstração só podem ser criados com DJANGO_DEBUG=1.")
        ConfiguracaoLoja.objects.get_or_create(pk=1)
        rows = [
            (
                "Vestidos",
                "vestidos",
                "Vestido Aurora",
                "vestido-aurora",
                "389.90",
                "vestido.jpg",
                "Nova coleção",
            ),
            (
                "Alfaiataria",
                "alfaiataria",
                "Trench Amélie",
                "trench-amelie",
                "459.90",
                "alfaiataria.jpg",
                "Nossa seleção",
            ),
            ("Calças", "calcas", "Calça Élise", "calca-elise", "249.90", "calca.jpg", ""),
            (
                "Essenciais",
                "essenciais",
                "Camisa Florence",
                "camisa-florence",
                "219.90",
                "essenciais.jpg",
                "Essencial",
            ),
        ]
        for ordem, (categoria, cat_slug, nome, slug, preco, img, etiqueta) in enumerate(rows):
            cat, _ = Categoria.objects.get_or_create(
                slug=cat_slug, defaults={"nome": categoria, "ordem": ordem}
            )
            p, criado = Produto.objects.get_or_create(
                slug=slug,
                defaults={
                    "titulo": nome,
                    "categoria": cat,
                    "preco": Decimal(preco),
                    "destaque": True,
                    "imagem_demo": "loja/img/" + img,
                    "etiqueta": etiqueta,
                    "descricao": "Uma peça para acompanhar os seus melhores momentos, com presença e delicadeza. "
                    "Produto ilustrativo para demonstração: substitua as fotos e os detalhes pelos da sua coleção.",
                    "composicao": "Cadastre aqui a composição real do produto e os cuidados indicados pelo fabricante.",
                },
            )
            if criado:
                for size in ["P", "M", "G"]:
                    Variacao.objects.create(produto=p, tamanho=size, cor="Conforme foto", estoque=8)
        self.stdout.write(self.style.SUCCESS("Demonstração criada. Fotos e produtos são ilustrativos."))
