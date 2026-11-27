"""Migração única (Fase 1): preenche as métricas dos diários já escritos (29/09 a 24/11/2026).

Só registra fatos escritos no diário: nada de humor ou qualidade de sono inferidos,
e gastos sem valor ficam de fora. Também cria notas mínimas para filmes/séries
citados no diário que ainda não tinham nota.

uv run python scripts/backfill_diario.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortex import diario  # noqa: E402
from cortex.vault import ENTRETENIMENTO, VAULT  # noqa: E402

NOVAS_NOTAS = {
    # arquivo: (tipo, observação do diário)
    "A Garota Secreta": ("filme", "Visto em [[2026-11-10]] — \"fraco\"."),
    "O Fim da Rua": ("filme", "Visto com Samantta em [[2026-11-17]]."),
    "Monstro Gentil": ("filme", "Visto em [[2026-11-21]]."),
    "007 - Sem Tempo para Morrer": ("filme", "Comecei a ver em [[2026-11-19]]."),
    "Black Doves": ("serie", "2 episódios em [[2026-11-16]] e 2 em [[2026-11-17]], quando terminou a temporada."),
    "Crystal Lake": ("serie", "Ep. 1 em [[2026-11-17]], mais 2 em [[2026-11-18]]."),
    "Profundezas": ("serie", "3 episódios com Clara em [[2026-11-21]]."),
}

# (data, argumentos do cortex.diario)
REGISTROS = [
    ("2026-10-20", ["sono", "--acordou", "03:00"]),
    ("2026-10-22", ["exercicio", "musculacao", "--hora", "16:00"]),
    ("2026-10-23", ["exercicio", "corrida", "--km", "6", "--hora", "20:00", "--obs", "Sprint do Lula, no centro"]),
    ("2026-10-31", ["gasto", "600", "Pix para Marina, ref. Samanta", "--categoria", "transferencia", "--hora", "11:00"]),
    ("2026-10-31", ["exercicio", "natacao", "--hora", "16:15"]),
    ("2026-11-01", ["sono", "--acordou", "03:00"]),
    ("2026-11-01", ["exercicio", "corrida", "--hora", "08:00"]),
    ("2026-11-01", ["gasto", "66", "Cerveja (aprox.)", "--categoria", "lazer", "--hora", "13:00"]),
    ("2026-11-03", ["exercicio", "natacao", "--hora", "17:00"]),
    ("2026-11-04", ["gasto", "2746.68", "IPVA 2026 (6x R$ 457,78 no cartão Itaú)", "--categoria", "contas", "--hora", "15:08"]),
    ("2026-11-04", ["gasto", "100", "João", "--categoria", "lazer", "--hora", "18:00"]),
    ("2026-11-05", ["sono", "--acordou", "05:18"]),
    ("2026-11-05", ["leitura", "Crônica de uma Morte Anunciada"]),
    ("2026-11-05", ["exercicio", "natacao", "--hora", "17:00"]),
    ("2026-11-05", ["gasto", "3000", "Pix para Samantta", "--categoria", "transferencia", "--hora", "18:59"]),
    ("2026-11-06", ["sono", "--acordou", "05:30"]),
    ("2026-11-06", ["leitura", "Crônica de uma Morte Anunciada"]),
    ("2026-11-06", ["gasto", "4000", "Pix para Samanta", "--categoria", "transferencia", "--hora", "08:30"]),
    ("2026-11-06", ["gasto", "550", "Mitre", "--categoria", "contas", "--hora", "08:43"]),
    ("2026-11-07", ["sono", "--acordou", "09:00"]),
    ("2026-11-07", ["gasto", "199", "Judith Comida de Vó", "--categoria", "lazer", "--hora", "13:00"]),
    ("2026-11-07", ["gasto", "102", "Bar do Fi", "--categoria", "lazer", "--hora", "17:02"]),
    ("2026-11-07", ["gasto", "78", "Rick", "--categoria", "lazer", "--hora", "20:00"]),
    ("2026-11-08", ["sono", "--acordou", "06:00"]),
    ("2026-11-08", ["exercicio", "corrida", "--hora", "07:15", "--obs", "Pampulha"]),
    ("2026-11-08", ["gasto", "500", "Nicolau (almoço)", "--categoria", "lazer", "--hora", "12:00"]),
    ("2026-11-08", ["gasto", "1200", "Para minha mãe", "--categoria", "transferencia", "--hora", "14:47"]),
    ("2026-11-09", ["sono", "--acordou", "05:18"]),
    ("2026-11-09", ["gasto", "178.99", "Cemig, ref. 06/10", "--categoria", "contas", "--hora", "08:49"]),
    ("2026-11-10", ["sono", "--acordou", "05:18"]),
    ("2026-11-10", ["exercicio", "pilates", "--hora", "16:30"]),
    ("2026-11-10", ["exercicio", "natacao", "--hora", "17:00"]),
    ("2026-11-10", ["filme", "A Garota Secreta"]),
    ("2026-11-11", ["sono", "--acordou", "05:50"]),
    ("2026-11-11", ["gasto", "1100", "Tirzepatida, 4 unidades (3x R$ 366,67)", "--categoria", "saude", "--hora", "14:30"]),
    ("2026-11-11", ["gasto", "58.05", "Comercial Quase Tudo", "--categoria", "alimentacao", "--hora", "16:16"]),
    ("2026-11-12", ["sono", "--acordou", "05:30"]),
    ("2026-11-12", ["exercicio", "natacao", "--km", "1.0", "--hora", "16:45"]),
    ("2026-11-12", ["gasto", "98", "Bar do Kim (R$ 78 + R$ 20 caixinha de Natal)", "--categoria", "lazer", "--hora", "19:20"]),
    ("2026-11-13", ["sono", "--acordou", "05:40"]),
    ("2026-11-13", ["leitura", "Crônica de uma Morte Anunciada", "--progresso", "fim", "--terminei"]),
    ("2026-11-13", ["gasto", "19.90", "Burger King", "--categoria", "alimentacao", "--hora", "12:30"]),
    ("2026-11-13", ["gasto", "103.03", "Copasa, setembro", "--categoria", "contas", "--hora", "18:16"]),
    ("2026-11-13", ["gasto", "100.13", "Copasa, outubro", "--categoria", "contas", "--hora", "18:17"]),
    ("2026-11-13", ["serie", "Noturno"]),
    ("2026-11-14", ["sono", "--acordou", "05:40"]),
    ("2026-11-14", ["gasto", "100", "João", "--categoria", "lazer", "--hora", "16:00"]),
    ("2026-11-14", ["gasto", "275.27", "Boi Zé", "--categoria", "lazer", "--hora", "21:44"]),
    ("2026-11-15", ["exercicio", "corrida", "--hora", "07:30", "--obs", "Pampulha, com minha irmã"]),
    ("2026-11-15", ["sono", "--dormiu", "21:30"]),
    ("2026-11-16", ["sono", "--acordou", "05:00", "--dormiu", "21:00"]),
    ("2026-11-16", ["serie", "Black Doves", "--episodios", "2"]),
    ("2026-11-17", ["sono", "--acordou", "05:00"]),
    ("2026-11-17", ["serie", "Black Doves", "--episodios", "2", "--terminei"]),
    ("2026-11-17", ["leitura", "O avesso da pele"]),
    ("2026-11-17", ["exercicio", "natacao", "--km", "0.85", "--hora", "17:00", "--obs", "tiros"]),
    ("2026-11-17", ["exercicio", "corrida", "--km", "8", "--hora", "18:30", "--obs", "Belvedere"]),
    ("2026-11-17", ["filme", "O Fim da Rua"]),
    ("2026-11-17", ["serie", "Crystal Lake", "--episodios", "1", "--ate", "T1E1"]),
    ("2026-11-18", ["sono", "--acordou", "05:00"]),
    ("2026-11-18", ["leitura", "O avesso da pele"]),
    ("2026-11-18", ["gasto", "49.90", "Torneira de jardim", "--categoria", "casa", "--hora", "17:15"]),
    ("2026-11-18", ["gasto", "31", "Ligadão", "--categoria", "lazer", "--hora", "17:30"]),
    ("2026-11-18", ["serie", "Crystal Lake", "--episodios", "2", "--ate", "T1E3"]),
    ("2026-11-19", ["sono", "--acordou", "05:40"]),
    ("2026-11-19", ["gasto", "200", "Pix para o Carioca (próximos cortes de cabelo)", "--categoria", "outros", "--hora", "16:00"]),
    ("2026-11-19", ["leitura", "O avesso da pele"]),
    ("2026-11-19", ["filme", "007 - Sem Tempo para Morrer", "--comecei"]),
    ("2026-11-20", ["sono", "--acordou", "05:30"]),
    ("2026-11-20", ["exercicio", "corrida", "--min", "45", "--hora", "08:10", "--obs", "ritmo leve"]),
    ("2026-11-21", ["sono", "--acordou", "06:30"]),
    ("2026-11-21", ["gasto", "130", "João (almoço)", "--categoria", "lazer", "--hora", "11:30"]),
    ("2026-11-21", ["filme", "Monstro Gentil"]),
    ("2026-11-21", ["serie", "Profundezas", "--episodios", "3"]),
    ("2026-11-21", ["leitura", "O avesso da pele"]),
    ("2026-11-21", ["serie", "Noturno"]),
    ("2026-11-22", ["sono", "--acordou", "07:00"]),
    ("2026-11-22", ["gasto", "21.90", "Levocetirizina para minha mãe", "--categoria", "saude", "--hora", "15:29"]),
    ("2026-11-22", ["gasto", "48", "Rick", "--categoria", "lazer", "--hora", "20:30"]),
    ("2026-11-23", ["sono", "--acordou", "05:50"]),
    ("2026-11-23", ["serie", "A Leste do Éden", "--episodios", "1", "--ate", "T1E4"]),
    ("2026-11-23", ["gasto", "100", "Bar do Fi", "--categoria", "lazer", "--hora", "18:35"]),
    ("2026-11-24", ["sono", "--acordou", "04:30"]),
    ("2026-11-24", ["gasto", "7.80", "Lanche", "--categoria", "alimentacao", "--hora", "09:22"]),
    ("2026-11-24", ["serie", "A Leste do Éden", "--episodios", "1", "--ate", "T1E5"]),
    ("2026-11-24", ["exercicio", "natacao", "--km", "0.75", "--hora", "17:00"]),
    ("2026-11-24", ["leitura", "O avesso da pele", "--progresso", "início do cap. 7"]),
]


def criar_notas() -> None:
    for nome, (tipo, obs) in NOVAS_NOTAS.items():
        pasta = {"filme": "filmes", "serie": "series"}[tipo]
        destino = ENTRETENIMENTO / pasta / f"{nome}.md"
        if destino.exists():
            continue
        modelo = (VAULT / "99-Templates" / f"{tipo}.md").read_text(encoding="utf-8")
        texto = modelo.replace('<% tp.file.title.replace(" - ", ": ") %>', nome.replace(" - ", ": "))
        if tipo == "serie":
            texto = texto.replace("temporada: 1\nepisodio: 0", "temporada:\nepisodio:")
        texto = texto.replace("## 🧾 Resumo\n- \n", f"## 🧾 Resumo\n- \n\n## 📅 Histórico\n- {obs}\n")
        texto = texto.replace("## 🧾 Trama\n- \n", f"## 🧾 Trama\n- \n\n## 📅 Histórico\n- {obs}\n")
        destino.write_text(texto, encoding="utf-8")
        print(f"nota criada: {destino.relative_to(VAULT)}")


def main() -> None:
    criar_notas()
    falhas = 0
    for data, args in REGISTROS:
        codigo = diario.main(["--data", data, *args])
        falhas += codigo
    print(f"\n{len(REGISTROS)} registros, {falhas} falhas")


if __name__ == "__main__":
    main()
