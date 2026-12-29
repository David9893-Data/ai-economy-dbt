# Natural-language assistant

Ask a business question, get an answer computed by the dbt semantic view.
The model runs locally with Ollama: no API key, no cost.

```
question → can the data answer? → local model picks metrics, dimensions, filters → Python writes the SQL → Snowflake semantic view
```

The model never writes SQL. It fills a constrained JSON plan, and refuses questions the data cannot answer.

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

Version 1, `qwen2.5-coder:7b`:

| Question set | Mode | Correct answers | Traps refused |
|---|---|---|---|
| Built with the assistant (15) | raw | 5/10 | 5/5 |
| | semantic | 8/10 | 5/5 |
| Written by a user, unseen (15) | raw | 1/10 | 5/5 |
| | semantic | 7/10 | 1/5 |

The semantic mode also gets the list of allowed values, and Python writes its SQL: the gain comes from the whole layer, not from the view alone.
