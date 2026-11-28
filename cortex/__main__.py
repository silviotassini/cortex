"""CLI do cortex.

  cortex atualizar [--forcar] [--sem-google] [--sem-vetores]   # vault + Google (usado pelo timer)
  cortex buscar "texto" [--tipo filme] [--limite 5]
  cortex perguntar "pergunta" [--tipo diario]                # resposta do GLM com fontes
  cortex mcp                                                   # servidor MCP (stdio)
  cortex web [--porta 8765]                                    # web app em http://127.0.0.1:8765
  cortex validar                                               # = python -m cortex.schema
"""

from __future__ import annotations

import argparse
import json
import sys


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="cortex", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("atualizar")
    a.add_argument("--forcar", action="store_true", help="reprocessa todas as notas")
    a.add_argument("--sem-google", action="store_true")
    a.add_argument("--sem-vetores", action="store_true")
    b = sub.add_parser("buscar")
    b.add_argument("consulta")
    b.add_argument("--tipo")
    b.add_argument("--limite", type=int, default=6)
    pg = sub.add_parser("perguntar")
    pg.add_argument("pergunta")
    pg.add_argument("--tipo")
    sub.add_parser("mcp")
    w = sub.add_parser("web")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--porta", type=int, default=8765)
    sub.add_parser("validar")
    args = p.parse_args(argv)

    if args.cmd == "mcp":
        from .mcp_server import main as servir
        servir()
        return 0
    if args.cmd == "web":
        from .web.app import main as web
        web(args.host, args.porta)
        return 0
    if args.cmd == "validar":
        from .schema import main as validar
        return validar()

    from . import db
    con = db.conectar()
    if args.cmd == "atualizar":
        from .indexar import indexar
        r = {"vault": indexar(con, vetores=not args.sem_vetores, forcar=args.forcar)}
        if not args.sem_google:
            from .google_sync import sincronizar
            r["google"] = sincronizar(con)
        print(json.dumps(r, ensure_ascii=False))
        return 1 if "erro" in r.get("google", {}) else 0
    if args.cmd == "buscar":
        from .consultas import buscar
        r = buscar(con, args.consulta, tipo=args.tipo, limite=args.limite)
        if r.get("aviso"):
            print(f"[{r['aviso']}]")
        for x in r["resultados"]:
            print(f"{x['relevancia']:5.2f}  {x['nota']}  › {x['secao']}\n       {x['trecho'][:160].replace(chr(10), ' ')}")
        return 0
    if args.cmd == "perguntar":
        from .perguntar import perguntar
        r = perguntar(con, args.pergunta, tipo=args.tipo)
        for chave in ("erro", "aviso"):
            if r.get(chave):
                print(f"[{chave}: {r[chave]}]", file=sys.stderr)
        if r.get("resposta"):
            print(r["resposta"])
        if r.get("fontes"):
            print("\nFontes:")
            for f in r["fontes"]:
                print(f"  [{f['n']}] {f['nota']}  › {f['secao']}")
        return 1 if r.get("erro") else 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
