# Natural-language assistant

Ask a business question, get an answer computed by the dbt semantic view.
The model runs locally with Ollama: no API key, no cost.

```
question → can the data answer? → local model picks metrics, dimensions, filters → Python writes the SQL → Snowflake semantic view
```

The model never writes SQL. It fills a constrained JSON plan, and a first step is there to refuse questions the data cannot answer.

## Run it

1. Install [Ollama](https://ollama.com), then `ollama pull qwen2.5-coder:7b`
2. Run `assistant/setup_role.sql` once in Snowflake (read-only role)
3. Copy `assistant/env.example` to `assistant/.env` and fill it in (it is git-ignored)
4. From the repo root:
   ```
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r assistant/requirements.txt
   python -m streamlit run assistant/app.py
   ```

Other settings: `OLLAMA_MODEL`, `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE`, `AI_SCHEMA`.

## Evaluate it

`python assistant/evaluate.py` runs the same questions twice, against the mart with column names only (`raw`) and through the semantic layer (`semantic`). Results go to `evals/`.

### Final score

Ten new questions, written after the assistant was frozen. Expected answers were set before the run, and the test was run once. Model: `qwen2.5-coder:7b`.

| Mode | Correct answers | Traps refused | Total |
|---|---|---|---|
| Column names only (`raw`) | 0/5 | 5/5 | 5/10 |
| Semantic layer (`semantic`) | **4/5** | 4/5 | **8/10** |

A trap is a question the data cannot answer, such as "What is the risk score for tech in Lyon?".

### How it got there

Same 30 questions at each step, 20 answerable and 10 traps. These questions guided the fixes, so this table shows progress, not reliability.

| Version | Main change | Correct answers | Traps refused |
|---|---|---|---|
| raw | Baseline, no semantic layer | 6/20 | 10/10 |
| v1 | Semantic view and constrained query plan | 15/20 | 6/10 |
| v2 | First step that decides whether the data can answer | 14/20 | 10/10 |
| v3 | Fixed rules on the plan, clearer metric definitions | 19/20 | 10/10 |

### What it still gets wrong

- **A place that is not in the data.** Asked to compare Asia and Europe, it filtered on a region named "Asia". The data only has East, South, Southeast and Central Asia, so it returned Europe alone, without a warning.
- **A trap close to the topic.** Asked whether new finance roles pay better than the ones removed, it returned risk figures. There is no salary in this data.

### Limits

- Ten questions give an indication, not a precise rate.
- The semantic mode also gets the list of allowed values, and Python writes its SQL. The gain comes from the whole layer, not from the view alone.
- The baseline refuses every trap, but it is often wrong without any error, for instance by filtering on `Retail` instead of `Retail & E-Commerce`.
