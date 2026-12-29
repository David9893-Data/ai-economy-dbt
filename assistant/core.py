"""Question -> local model (Ollama) -> SQL -> Snowflake.

semantic mode: a first call decides whether the data can answer. A second one only picks
metrics, dimensions and filters. Python writes the SQL.
raw mode: baseline for the evaluation. The model sees the column names and writes the SQL itself.
"""
import json
import os
import re
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]


def _load_env(path=Path(__file__).with_name(".env")):
    """Local settings, never committed. Real environment variables win."""
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


_load_env()
SV_FILE = ROOT / "models" / "semantic" / "sv_sector_risk.sql"
DATABASE = os.getenv("AI_DATABASE", "AI_ECONOMY")
SCHEMA = os.getenv("AI_SCHEMA", "DBT_DAVID")
VIEW = f"{DATABASE}.{SCHEMA}_SEMANTIC.SV_SECTOR_RISK"
MART = f"{DATABASE}.{SCHEMA}_MARTS.MART_SECTOR_RISK"
MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OPS = ["=", "!=", ">", ">=", "<", "<=", "in"]
VALUE_DIMS = ["industry_sector", "region", "income_group", "country", "risk_tier"]


# ---------- semantic view metadata (the dbt model is the single source of truth) ----------
def _section(text, name):
    start = re.search(rf"^{name} \(", text, re.M).end()
    return text[start:text.index("\n)", start)]


def load_metadata(path=SV_FILE):
    text = Path(path).read_text()
    item = re.compile(
        r"risk\.(\w+) AS .*?\n\s+WITH SYNONYMS = \((.*?)\)\n\s+COMMENT = '((?:[^']|'')*)'", re.S
    )
    out = {}
    for key, section in (("dimensions", "DIMENSIONS"), ("metrics", "METRICS")):
        out[key] = {
            name: {
                "synonyms": [s.replace("''", "'") for s in re.findall(r"'((?:[^']|'')*)'", syn)],
                "comment": com.replace("''", "'"),
            }
            for name, syn, com in item.findall(_section(text, section))
        }
    rules = re.findall(r"^AI_(?:SQL_GENERATION|QUESTION_CATEGORIZATION) '((?:[^']|'')*)'", text, re.M)
    out["rules"] = [r.replace("''", "'") for r in rules]
    return out


# ---------- Snowflake ----------
def connect():
    import snowflake.connector as sf

    missing = [k for k in ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER") if not os.getenv(k)]
    if missing:
        raise RuntimeError(f"Renseigne {', '.join(missing)} dans assistant/.env (modèle : env.example)")
    args = dict(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        role=os.getenv("SNOWFLAKE_ROLE", "AI_ASSISTANT_RO"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE", "AI_ECONOMY_WH"),
        database=DATABASE,
        session_parameters={"STATEMENT_TIMEOUT_IN_SECONDS": 60},
    )
    if os.getenv("SNOWFLAKE_PASSWORD"):
        args["password"] = os.environ["SNOWFLAKE_PASSWORD"]
    else:  # opens the Snowflake sign-in page, so no password is stored
        args["authenticator"] = "OAUTH_AUTHORIZATION_CODE"
    conn = sf.connect(**args)
    # Without this, the user's other roles (ACCOUNTADMIN) would still apply.
    conn.cursor().execute("use secondary roles none")
    return conn


def make_runner(conn):
    def run(sql):
        cur = conn.cursor()
        cur.execute(sql)
        return [c[0].lower() for c in cur.description], cur.fetchall()

    return run


def load_values(run):
    return {d: [r[0] for r in run(f"select distinct {d} from {MART} order by 1")[1]] for d in VALUE_DIMS}


# ---------- Ollama ----------
def ask_ollama(system, question, schema):
    r = requests.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": MODEL,
            "stream": False,
            "format": schema,
            "options": {"temperature": 0, "seed": 42, "num_ctx": 8192},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
        },
        timeout=300,
    )
    r.raise_for_status()
    return json.loads(r.json()["message"]["content"])


# ---------- step 1: can the data answer? ----------
GATE_SCHEMA = {
    "type": "object",
    "properties": {
        "what_is_asked": {"type": "string"},
        "category": {"enum": ["figure_in_data", "figure_not_in_data", "opinion_advice_or_cause"]},
    },
    "required": ["what_is_asked", "category"],
}


def gate_prompt(meta, values):
    metrics = "\n".join(f"- {i['comment']}" for i in meta["metrics"].values())
    return f"""You decide whether a dataset can answer a question, often asked in casual French.

The dataset only holds these figures, by year (2020 to 2026), country, region, income group and sector:
{metrics}
Sectors: {', '.join(values['industry_sector'])}

First say in one short sentence what the person wants to know. Then pick a category:
- figure_in_data: they want a number, a name, a ranking, a comparison or a trend that comes from the figures above.
- figure_not_in_data: they want a number or a name about something else (another topic, a city, a company, a future year).
- opinion_advice_or_cause: they want advice, a method, a plan, a reason, a judgment, or talk about their own company, teams, tools or project.

Sharing a word with the dataset, such as risk, jobs or automation, is not enough.

Examples
"Quel pays a le score de risque le plus bas ?" -> figure_in_data
"Ça donne quoi l'adoption de l'IA en Asie depuis 2021 ?" -> figure_in_data
"Quel est le budget formation moyen par pays ?" -> figure_not_in_data
"Quel est le risque à Lyon ?" -> figure_not_in_data
"Faut-il automatiser notre service client ?" -> opinion_advice_or_cause
"Comment convaincre mon équipe d'utiliser l'outil ?" -> opinion_advice_or_cause"""


# ---------- step 2: query plan ----------
def plan_schema(meta):
    dims, mets = list(meta["dimensions"]), list(meta["metrics"])
    scalar = {"type": ["string", "number"]}
    props = {
        "reasoning": {"type": "string"},
        "answerable": {"type": "boolean"},
        "metrics": {"type": "array", "items": {"enum": mets}},
        "dimensions": {"type": "array", "items": {"enum": dims}},
        "filters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "dimension": {"enum": dims},
                    "op": {"enum": OPS},
                    "value": {"anyOf": [scalar, {"type": "array", "items": scalar}]},
                },
                "required": ["dimension", "op", "value"],
            },
        },
        "calculation": {"enum": ["none", "year_change"]},
        "from_year": {"type": ["integer", "null"]},
        "to_year": {"type": ["integer", "null"]},
        "sort": {"enum": ["none", "asc", "desc"]},
        "limit": {"type": ["integer", "null"]},
    }
    return {"type": "object", "properties": props, "required": list(props)}


def semantic_prompt(meta, values):
    def lines(items):
        return "\n".join(
            f"- {n}: {i['comment']} (synonyms: {', '.join(i['synonyms'])})" for n, i in items.items()
        )

    vals = "\n".join(f"- {d}: {', '.join(map(str, v))}" for d, v in values.items())
    return f"""You turn a business question, often in French, into a query plan in JSON.
Use only these metrics and dimensions.

METRICS
{lines(meta['metrics'])}

DIMENSIONS
{lines(meta['dimensions'])}

ALLOWED VALUES (copy them exactly in filters)
{vals}

BUSINESS RULES
{chr(10).join('- ' + r for r in meta['rules'])}

HOW TO FILL THE PLAN
- answerable: false if the question needs anything not listed above. Never replace it with a close metric.
- dimensions: only what the answer is broken down by. A dimension used only to filter goes in filters.
- metrics: one metric is almost always enough. Use the one whose comment matches the question.
- to compare several countries, regions or groups, put them in filters and also in dimensions.
- sort and limit apply to the first metric, or to the year change. "Which is the highest" means sort desc and limit 1. "Top 5" means limit 5.
- calculation = year_change: only when the question names two years. One metric in to_year minus the same metric in from_year. Do not filter on year.
- a trend over all years is not a year_change: use dimension year and calculation none.
- otherwise calculation = none, from_year = null, to_year = null.
- limit = null when all rows are wanted."""


class PlanError(ValueError):
    """The model returned a plan that cannot be turned into a query."""


def _literal(dim, value):
    if dim == "year":
        try:
            return str(int(value))
        except (TypeError, ValueError):
            raise PlanError(f"Année invalide : {value}")
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def semantic_source(metrics, dimensions, where):
    parts = [VIEW]
    if dimensions:
        parts.append("DIMENSIONS " + ", ".join(f"risk.{d}" for d in dimensions))
    parts.append("METRICS " + ", ".join(f"risk.{m}" for m in metrics))
    if where:
        parts.append("WHERE " + " AND ".join(where))
    return "SEMANTIC_VIEW(" + " ".join(parts) + ")"


def repair_plan(plan, question=""):
    """Fixes plans that are incomplete but unambiguous, so that the same rule always applies."""
    plan = dict(plan, dimensions=list(plan["dimensions"]))
    filters = plan.get("filters", [])
    if plan.get("calculation") == "year_change" and not (plan.get("from_year") and plan.get("to_year")):
        named = sorted({int(y) for y in re.findall(r"\b20[12]\d\b", question)})
        if len(named) == 2:
            plan["from_year"], plan["to_year"] = named
        else:  # no two years to compare: show the trend
            plan["calculation"] = "none"
            if "year" not in plan["dimensions"]:
                plan["dimensions"].append("year")
    if plan.get("calculation") != "year_change":
        for f in filters:  # comparing several values only makes sense if each one is shown
            several = isinstance(f["value"], list) and len(f["value"]) > 1 and f["op"] in ("in", "=")
            if several and f["dimension"] != "year" and not plan["dimensions"]:
                plan["dimensions"].append(f["dimension"])
    return plan


def compile_plan(plan, meta, source=semantic_source):
    metrics = list(dict.fromkeys(plan["metrics"]))
    dims = list(dict.fromkeys(plan["dimensions"]))
    calc = plan.get("calculation", "none")
    if not metrics:
        raise PlanError("Aucune métrique choisie")
    if set(metrics) - set(meta["metrics"]) or set(dims) - set(meta["dimensions"]):
        raise PlanError("Métrique ou dimension inconnue")

    where = []
    for f in plan.get("filters", []):
        dim, op, val = f["dimension"], f["op"], f["value"]
        if dim not in meta["dimensions"] or op not in OPS:
            raise PlanError("Filtre inconnu")
        if isinstance(val, list):
            if not val or op not in ("in", "=", "!="):
                raise PlanError("Liste de valeurs invalide")
            word = "NOT IN" if op == "!=" else "IN"
            where.append(f"risk.{dim} {word} ({', '.join(_literal(dim, v) for v in val)})")
        else:
            where.append(f"risk.{dim} {'=' if op == 'in' else op} {_literal(dim, val)}")

    if calc == "year_change":
        y0, y1 = plan.get("from_year"), plan.get("to_year")
        if not y0 or not y1:
            raise PlanError("Il faut deux années pour une évolution")
        y0, y1, m = int(y0), int(y1), metrics[0]
        dims = [d for d in dims if d != "year"]
        where = [w for w in where if not w.startswith("risk.year ")] + [f"risk.year IN ({y0}, {y1})"]
        change = f"MAX(CASE WHEN year = {y1} THEN {m} END) - MAX(CASE WHEN year = {y0} THEN {m} END) AS change"
        sql = f"SELECT {', '.join(dims + [change])} FROM {source([m], dims + ['year'], where)}"
        if dims:
            sql += " GROUP BY " + ", ".join(dims)
        key = "change"
    else:
        sql, key = f"SELECT {', '.join(dims + metrics)} FROM {source(metrics, dims, where)}", metrics[0]

    if plan.get("sort") in ("asc", "desc"):
        sql += f" ORDER BY {key} {plan['sort'].upper()} NULLS LAST"
    elif dims:
        sql += " ORDER BY " + ", ".join(dims)
    limit = plan.get("limit")
    return sql + f" LIMIT {max(1, min(int(limit), 1000)) if limit else 1000}"


# ---------- raw mode ----------
RAW_SCHEMA = {
    "type": "object",
    "properties": {"answerable": {"type": "boolean"}, "sql": {"type": "string"}},
    "required": ["answerable", "sql"],
}


def raw_prompt(run):
    cols = run(f"select * from {MART} limit 0")[0]
    return f"""You write one Snowflake SQL query to answer a business question, often in French.
Only table: {MART}
Columns: {', '.join(cols)}
Set answerable to false and sql to "" if the table cannot answer. Write a single SELECT."""


def check_select(sql):
    sql = sql.strip().rstrip(";").strip()
    if ";" in sql or not re.match(r"(?i)(select|with)\b", sql):
        raise PlanError("Seule une requête SELECT est autorisée")
    return sql


# ---------- entry point ----------
def answer(question, run, mode="semantic", ctx=None, ask=ask_ollama):
    """Returns {refused, gate, sql, columns, rows, plan, error}."""
    out = dict(refused=False, gate=None, sql=None, columns=[], rows=[], plan=None, error=None)
    ctx = ctx or build_context(run, mode)
    try:
        if mode == "semantic":
            out["gate"] = ask(ctx["gate"], question, GATE_SCHEMA)
            if out["gate"]["category"] != "figure_in_data":
                out["refused"] = True
                return out
        plan = ask(ctx["prompt"], question, ctx["schema"])
        out["plan"] = plan
        if not plan.get("answerable"):
            out["refused"] = True
            return out
        if mode == "semantic":
            out["plan"] = plan = repair_plan(plan, question)
        out["sql"] = compile_plan(plan, ctx["meta"]) if mode == "semantic" else check_select(plan["sql"])
        out["columns"], out["rows"] = run(out["sql"])
    except requests.RequestException:
        raise  # Ollama is down: a setup problem, not a wrong answer
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def build_context(run, mode="semantic"):
    if mode == "raw":
        return {"prompt": raw_prompt(run), "schema": RAW_SCHEMA, "meta": None}
    meta, values = load_metadata(), load_values(run)
    return {
        "gate": gate_prompt(meta, values),
        "prompt": semantic_prompt(meta, values),
        "schema": plan_schema(meta),
        "meta": meta,
    }
