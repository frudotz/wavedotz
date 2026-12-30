from datetime import date, timedelta

from auralith.core.contracts import PreferenceStatus as Status
from auralith.evaluation.suite import compare
from auralith.memory.preferences import identity, latest
from auralith.memory.vault import Vault, WriteResult
from auralith.storage.db import Database


def _report(vault: Vault, name: str, period: str, lines: list[str]) -> WriteResult:
    id = f"{name}-{period}"
    return vault.write_note(f"11-LearningReports/{id}.md",
                            dict(id=id, kind="report", status="draft", ai_access=False), "\n".join(lines))


def weekly_report(db: Database, vault: Vault, today: date | None = None) -> WriteResult:
    day = today or date.today()
    start = day - timedelta(days=day.weekday()+7)
    lines = ["# Haftalık inceleme", "## Güncel adaylar"]
    seen = set()
    prefs = latest(db)
    for p in prefs:
        key = identity(p.claim, p.scope)
        if p.status == Status.CANDIDATE and key not in seen:
            lines.append(f"- {p.id} — {p.claim}")
            seen.add(key)
    lines.append("## Çelişkiler")
    lines.extend(f"- {p.id} — {', '.join(p.contradicting_ids)}" for p in prefs if p.contradicting_ids)
    lines.append("## Geçen haftanın hataları")
    for row in db.all("""SELECT error, count(*) n FROM runs WHERE error!=''
        AND date(start_at,'localtime')>=? AND date(start_at,'localtime')<?
        GROUP BY error ORDER BY n DESC,error LIMIT 10""", (str(start), str(start+timedelta(days=7)))):
        lines.append(f"- {row['n']} × {row['error'][:160]}")
    return _report(vault, "weekly", start.strftime("%G-W%V"), lines)


def monthly_report(db: Database, vault: Vault, today: date | None = None) -> WriteResult:
    period = ((today or date.today()).replace(day=1)-timedelta(days=1)).strftime("%Y-%m")
    lines = ["# Aylık kullanım"]
    for row in db.all("""SELECT provider, model, currency, count(*) n, sum(seconds) seconds,
        sum(cost) cost, sum(input_tokens) i, sum(output_tokens) o FROM provider_usage
        WHERE strftime('%Y-%m',created_at,'localtime')=? GROUP BY provider,model,currency
        ORDER BY provider,model,currency""", (period,)):
        lines.append(f"- {row['provider']} / {row['model']} — {row['n']} çağrı, {row['seconds']:.1f} sn, "
                     f"{row['i']} / {row['o']} token, {row['cost']} {row['currency'] or ''}")
    lines.append("## Ayrılmış test kümesi")
    suites: dict[str, dict[str, dict[str, float]]] = {}
    rows = db.all("""SELECT suite_version,policy_version,case_id,min(passed) ok,avg(human_score) score
        FROM eval_results JOIN eval_cases ON case_id=eval_cases.id WHERE split='holdout'
        AND strftime('%Y-%m',created_at,'localtime')=? GROUP BY suite_version,policy_version,case_id
        ORDER BY suite_version,min(created_at),policy_version,case_id""", (period,))
    for r in rows:
        scores = suites.setdefault(r["suite_version"], {}).setdefault(r["policy_version"], {})
        if not r["ok"]:
            lines.append(f"- Kapı hatası — {r['policy_version']} / {r['case_id']}")
        elif r["score"] is not None:
            scores[r["case_id"]] = r["score"]
    for suite, policies in suites.items():
        base = next(iter(policies))
        lines.append(f"### {suite} — ilk ölçülen sürüm {base}")
        for policy, scores in policies.items():
            if policy != base:
                ids = sorted(scores.keys() & policies[base].keys())
                result = compare([policies[base][i] for i in ids], [scores[i] for i in ids])
                lines.append(f"- {policy} — {len(ids)} eşleşme, fark {result['delta']}, {result['note']}")
    return _report(vault, "monthly", period, lines)


def quarterly_report(db: Database, vault: Vault, today: date | None = None) -> WriteResult:
    day = today or date.today()
    lines = ["# Müzikal kimlik taslağı", "Hangi tercihleri koruyalım veya değiştirelim?"]
    lines.extend(f"- {p.id} — {p.claim}" for p in latest(db) if p.status == Status.CONFIRMED)
    return _report(vault, "quarterly", f"{day.year}-Q{(day.month-1)//3+1}", lines)
