from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils.text import slugify

from acessorios.models import Acessorios
from loja.models import Categoria, Produto, Variacao
from produtos.models import Camisa, Infantil, Sapato, Terno


class Command(BaseCommand):
    help = "Copia o catálogo original, mantendo-o intacto. Produtos importados ficam inativos, sem estoque."

    def handle(self, *args, **options):
        count = 0
        for model, nome in [
            (Terno, "Ternos"),
            (Camisa, "Camisas"),
            (Sapato, "Sapatos"),
            (Infantil, "Infantil"),
            (Acessorios, "Acessórios"),
        ]:
            cat, _ = Categoria.objects.get_or_create(
                slug="original-" + slugify(nome), defaults={"nome": nome}
            )
            for old in model.objects.all():
                title = getattr(old, "titulo", None) or getattr(old, "nome", "")
                key = f"{model._meta.label_lower}:{old.pk}"
                p, criado = Produto.objects.get_or_create(
                    origem_legado=key,
                    defaults={
                        "titulo": title,
                        "slug": f"{slugify(title)[:125]}-{model._meta.model_name}-{old.pk}",
                        "categoria": cat,
                        "descricao": old.descricao or "",
                        "img": old.img.name,
                        "preco": Decimal("1.00"),
                        "ativo": False,
                        "estoque": 0,
                    },
                )
                if criado:
                    tamanhos = (
                        list(old.tamanho.values_list("numero", flat=True))
                        if model is Terno
                        else ([str(old.tamanho)] if hasattr(old, "tamanho") else [])
                    )
                    for tamanho in tamanhos:
                        Variacao.objects.create(
                            produto=p, tamanho=tamanho, cor=getattr(old, "cor", ""), estoque=0
                        )
                    count += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"{count} produtos importados, inativos. Cadastre preços reais e estoque antes de ativar."
            )
        )
