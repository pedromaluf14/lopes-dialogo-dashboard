"""Junta no rd.json os números do RD Station Marketing trazidos pelo conector do Claude.

Usado pela tarefa agendada diária (o GitHub não tem acesso às estatísticas de e-mail do RD).
Entrada: uma pasta com
  wf-AAAA-MM-DD.json  -> resposta de emails_by_workflow_analytics para UM dia (start_date = end_date)
  campaigns.json      -> resposta de emails_by_campaign_analytics para a janela inteira
Uso: python scripts/rd_merge.py PASTA

Mesma regra do fetch_rd.py: o RD agrupa pela data de ENVIO e devolve totais acumulados, então
cada dia rebuscado substitui o que havia antes naquele dia; dias não rebuscados ficam como estavam.
"""
import datetime as dt
import glob
import json
import os
import sys
from zoneinfo import ZoneInfo

OUT = "rd.json"
FIELDS = ("delivered", "opened", "clicked", "bounced", "unsubscribed")
MAX_BACK = 44
FIRST_DAY = "2026-11-01"


def count(row, name):
    for k in (f"email_{name}_unique_count", f"email_{name}_count"):
        if row.get(k) is not None:
            return int(row[k] or 0)
    return 0


def nums(row):
    return [count(row, f) for f in FIELDS] + [int(row.get("contacts_count") or 0)]


def load(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    # aceita a resposta crua ou embrulhada num campo de texto
    if isinstance(d, dict) and "content" in d and isinstance(d["content"], list):
        d = json.loads(d["content"][0]["text"])
    return d


def main(folder):
    today = dt.datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    start = max(today - dt.timedelta(days=MAX_BACK), dt.date.fromisoformat(FIRST_DAY))
    try:
        old = load(OUT)
    except (FileNotFoundError, json.JSONDecodeError):
        old = {}

    workflows = old.get("workflows", {})
    days_done = []
    for path in sorted(glob.glob(os.path.join(folder, "wf-*.json"))):
        ds = os.path.basename(path)[3:13]
        dt.date.fromisoformat(ds)  # valida o nome
        for emails in workflows.values():
            for days in emails.values():
                days.pop(ds, None)
        for r in load(path).get("workflow_email_statistics", []):
            n = nums(r)
            if not any(n):
                continue
            wf = r.get("workflow_name") or "Régua sem nome"
            em = r.get("email_name") or r.get("workflow_action_name") or "E-mail"
            cell = workflows.setdefault(wf, {}).setdefault(em, {})
            prev = cell.get(ds, [0] * len(n))
            cell[ds] = [x + y for x, y in zip(prev, n)]
        days_done.append(ds)
    # descarta dias fora da janela do RD
    for emails in workflows.values():
        for days in emails.values():
            for d in [d for d in days if d < start.isoformat()]:
                days.pop(d)

    campaigns = {c["name"]: c for c in old.get("campaigns", [])}
    cpath = os.path.join(folder, "campaigns.json")
    if os.path.exists(cpath):
        for r in load(cpath).get("emails", []):
            name = r.get("campaign_name") or "Disparo"
            sent = (r.get("send_at") or "")[:10] or today.isoformat()
            campaigns[name] = {"name": name, "sentAt": sent, "n": nums(r)}

    out = {
        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "start": start.isoformat(),
        "fields": list(FIELDS) + ["contacts"],
        "workflows": workflows,
        "campaigns": sorted(campaigns.values(), key=lambda c: c["sentAt"], reverse=True),
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    tot = [0] * 6
    for emails in workflows.values():
        for days in emails.values():
            for v in days.values():
                tot = [a + b for a, b in zip(tot, v)]
    print(f"rd.json: dias rebuscados {days_done[0] if days_done else '-'}..{days_done[-1] if days_done else '-'}; "
          f"réguas {len(workflows)}; entregues {tot[0]}, aberturas {tot[1]}, cliques {tot[2]}; disparos {len(campaigns)}.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "rd_in")
