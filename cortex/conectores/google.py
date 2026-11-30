"""Conector do Google: copia Agenda e Tarefas para o banco (e conclui/reabre tarefas pela web).

O Google é o dono desses dados; o banco é um espelho.

Usa o token OAuth em GOOGLE_TOKEN (cortex.toml: google.token); quando o access token expira,
renova e grava de volta no mesmo arquivo.
"""

from __future__ import annotations

import datetime as dt
import time

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from .. import db
from ..config import GOOGLE_DIAS_ANTES, GOOGLE_DIAS_DEPOIS, GOOGLE_TOKEN, TZ

NOME = "google"
ESCOPOS = ["https://www.googleapis.com/auth/calendar", "https://www.googleapis.com/auth/tasks"]


def disponivel() -> str | None:
    return None if GOOGLE_TOKEN.is_file() else f"sem token do Google em {GOOGLE_TOKEN}"


def credenciais() -> Credentials:
    creds = Credentials.from_authorized_user_file(str(GOOGLE_TOKEN), ESCOPOS)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            GOOGLE_TOKEN.write_text(creds.to_json())
        else:
            raise RuntimeError(f"token do Google inválido em {GOOGLE_TOKEN}: gere um novo token (escopos calendar + tasks) para reautorizar")
    return creds


def _data_evento(d: dict) -> str:
    return d.get("dateTime") or d.get("date")


def sync_agenda(con, creds) -> int:
    svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
    agora = dt.datetime.now(TZ)
    t_min = (agora - dt.timedelta(days=GOOGLE_DIAS_ANTES)).isoformat()
    t_max = (agora + dt.timedelta(days=GOOGLE_DIAS_DEPOIS)).isoformat()
    agendas = [a for a in svc.calendarList().list().execute().get("items", [])
               if a.get("selected") or a.get("primary")]
    linhas = []
    for ag in agendas:
        token = None
        while True:
            r = svc.events().list(calendarId=ag["id"], timeMin=t_min, timeMax=t_max, singleEvents=True,
                                  orderBy="startTime", maxResults=2500, pageToken=token).execute()
            for e in r.get("items", []):
                if e.get("status") == "cancelled":
                    continue
                linhas.append((
                    e["id"] + "@" + ag["id"], ag.get("summaryOverride") or ag.get("summary"),
                    e.get("summary", "(sem título)"), _data_evento(e["start"]), _data_evento(e["end"]),
                    int("date" in e["start"]), e.get("location"), e.get("description"), e.get("htmlLink")))
            token = r.get("nextPageToken")
            if not token:
                break
    con.execute("DELETE FROM g_eventos")
    con.executemany("INSERT OR REPLACE INTO g_eventos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", linhas)
    return len(linhas)


def sync_tarefas(con, creds) -> int:
    svc = build("tasks", "v1", credentials=creds, cache_discovery=False)
    linhas = []
    for lista in svc.tasklists().list(maxResults=100).execute().get("items", []):
        token = None
        while True:
            r = svc.tasks().list(tasklist=lista["id"], showCompleted=True, showHidden=True,
                                 maxResults=100, pageToken=token).execute()
            for t in r.get("items", []):
                if not t.get("title"):
                    continue
                venc = t.get("due", "")[:10] or None  # Tasks só guarda a data
                linhas.append((t["id"], lista["title"], t["title"], t.get("notes"), venc,
                               t.get("status"), t.get("completed"), t.get("updated"), lista["id"]))
            token = r.get("nextPageToken")
            if not token:
                break
    con.execute("DELETE FROM g_tarefas")
    con.executemany("INSERT OR REPLACE INTO g_tarefas VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", linhas)
    return len(linhas)


def marcar_tarefa(con, tarefa_id: str, concluida: bool) -> dict:
    """Conclui (ou reabre) uma tarefa no Google Tasks e atualiza a cópia local."""
    r = con.execute("SELECT lista_id, titulo FROM g_tarefas WHERE id = ?", (tarefa_id,)).fetchone()
    if not r or not r["lista_id"]:
        raise LookupError("tarefa não encontrada no índice (rode cortex atualizar)")
    svc = build("tasks", "v1", credentials=credenciais(), cache_discovery=False)
    corpo = {"status": "completed"} if concluida else {"status": "needsAction", "completed": None}
    t = svc.tasks().patch(tasklist=r["lista_id"], task=tarefa_id, body=corpo).execute()
    con.execute("UPDATE g_tarefas SET status = ?, concluida = ?, atualizada = ? WHERE id = ?",
                (t.get("status"), t.get("completed"), t.get("updated"), tarefa_id))
    con.commit()
    return {"id": tarefa_id, "titulo": r["titulo"], "status": t.get("status")}


def importar(con, forcar: bool = False) -> dict:
    """Substitui o espelho de eventos e tarefas pelo estado atual do Google. Faz commit."""
    try:
        creds = credenciais()
        r = {"eventos": sync_agenda(con, creds), "tarefas": sync_tarefas(con, creds)}
        db.meta_set(con, "google_em", time.time())
        con.commit()
        return r
    except Exception as e:
        con.rollback()
        return {"erro": f"{type(e).__name__}: {e}"}
