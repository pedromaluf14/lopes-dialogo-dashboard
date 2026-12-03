"""Atualiza manychat.json a partir da planilha "MANYCHAT | Apê Certo (Lopes Diálogo)".

A planilha é preenchida pelo ManyChat (ação "Inserir linha" do Google Sheets):
  Data | Evento (interagiu | whatsapp) | Origem (comentario | direct_story) | ID ManyChat | Nome | Usuario IG
Usado pela tarefa agendada diária: ela exporta a planilha em CSV pelo conector do Google Drive e roda
  python scripts/manychat_merge.py CAMINHO_DO_CSV

O que vai para o painel (sem nomes nem @, só contagens):
  daily[AAAA-MM-DD] = {"i": pessoas que interagiram, "w": pessoas que foram para o WhatsApp,
                       "src": {origem: [i, w]}}
Cada pessoa conta uma vez por dia em cada evento. O "baseline" (totais do ManyChat antes da planilha)
fica como está e o painel soma os dois.
"""
import csv
import datetime as dt
import json
import sys

OUT = "manychat.json"
IGNORAR_IDS = {"2132351154"}   # contas de teste da equipe (Pedro)


def main(path):
    with open(OUT, encoding="utf-8") as f:
        mc = json.load(f)
    seen = {}   # (dia, evento, origem) -> set de IDs
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            uid = (r.get("ID ManyChat") or "").strip()
            ev = (r.get("Evento") or "").strip().lower()
            src = (r.get("Origem") or "").strip().lower() or "outro"
            raw = (r.get("Data") or "").strip()
            if not uid or uid in IGNORAR_IDS or ev not in ("interagiu", "whatsapp") or not raw:
                continue
            day = None
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
                try:
                    day = dt.datetime.strptime(raw[:19], fmt).date().isoformat()
                    break
                except ValueError:
                    pass
            if not day:
                continue
            seen.setdefault((day, ev, src), set()).add(uid)
    daily = {}
    for (day, ev, src), ids in seen.items():
        d = daily.setdefault(day, {"i": 0, "w": 0, "src": {}})
        k = "i" if ev == "interagiu" else "w"
        d[k] += len(ids)
        s = d["src"].setdefault(src, [0, 0])
        s[0 if k == "i" else 1] += len(ids)
    mc["daily"] = dict(sorted(daily.items()))
    mc["updatedAt"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(mc, f, ensure_ascii=False, separators=(",", ":"))
    ti = sum(d["i"] for d in daily.values()); tw = sum(d["w"] for d in daily.values())
    print(f"manychat.json: {len(daily)} dias na planilha, {ti} interagiram, {tw} foram para o WhatsApp (sem contar o acumulado anterior).")


if __name__ == "__main__":
    main(sys.argv[1])
