import re

import pandas as pd
import requests
import streamlit as st

import core

st.set_page_config(page_title="AI Economy Assistant", page_icon="📊")
st.title("AI Economy Assistant")
st.caption("Pose une question sur le risque d'automatisation par secteur, pays et année. Données de démonstration, en partie synthétiques.")

ABOUT = """
Ces données décrivent **l'effet de l'IA sur l'emploi** dans 80 pays et 10 secteurs, de 2020 à mi-2026.
Elles sont en partie synthétiques : elles servent de démonstration, pas de source sur le marché.

**Ce que tu peux demander**
- Le **score de risque**, de 0 à 1 : plus il est haut, plus le secteur est exposé
- L'**adoption de l'IA**
- Les **annonces de licenciements** liées à l'IA (des annonces, pas des personnes)
- La part d'**emplois déplacés** et de **nouveaux rôles**

**Par** année, pays, région, groupe de revenu, secteur ou niveau de risque.

**Ce qui n'y est pas** : salaires, chômage, villes, entreprises, prévisions et causes.
"""
# Questions about the data itself, not about a figure: answered with the text above.
ABOUT_QUESTION = re.compile(
    r"donn[ée]es.*(parle|contien|quoi|repr[ée]sent)|(quoi|quelles|contien).*donn[ée]es"
    r"|(que|quoi|qu'est-ce que).*(tu (sais|peux)|(sais|peux)[- ]tu)|tu (sais|peux) (faire|r[ée]pondre)",
    re.I,
)

with st.expander("De quoi parlent les données ?"):
    st.markdown(ABOUT)


@st.cache_resource(show_spinner="Connexion à Snowflake…")
def setup():
    run = core.make_runner(core.connect())
    return run, core.build_context(run)


run, ctx = setup()
examples = [
    "Quels sont les 5 secteurs les plus exposés au risque ?",
    "Comment évolue le score de risque moyen par année ?",
    "Quel est le salaire moyen dans la finance ?",
]
clicked = None
for col, ex in zip(st.columns(len(examples)), examples):
    if col.button(ex, width="stretch"):
        clicked = ex
question = st.chat_input("Ta question") or clicked

if question:
    st.chat_message("user").write(question)
    with st.chat_message("assistant"):
        if ABOUT_QUESTION.search(question.replace("’", "'")):
            st.markdown(ABOUT)
            st.stop()
        try:
            with st.spinner(f"{core.MODEL} réfléchit…"):
                res = core.answer(question, run, ctx=ctx)
        except requests.RequestException as e:
            st.error(f"Ollama ne répond pas, ou le modèle {core.MODEL} n'est pas installé. ({e})")
            st.stop()
        if res["refused"]:
            st.warning("Je ne peux pas répondre : cette information n'est pas dans les données.")
        elif res["error"]:
            st.error("Je n'ai pas réussi à construire une requête fiable. Reformule ta question.")
            st.caption(res["error"])
        elif not res["rows"]:
            st.info("Aucune ligne ne correspond à cette question.")
        else:
            df = pd.DataFrame(res["rows"], columns=res["columns"])
            num = [c for c in df.columns if c in ctx["meta"]["metrics"] or c == "change"]
            df[num] = df[num].astype(float)
            if len(df) == 1 and len(num) == 1:
                label = " · ".join(str(df[c][0]) for c in df.columns if c not in num)
                st.metric(label or num[0], f"{df[num[0]][0]:,.3f}".rstrip("0").rstrip("."))
            else:
                st.dataframe(df, hide_index=True, width="stretch")
            if list(df.columns[:1]) == ["year"] and len(df.columns) == 2 and len(df) > 1:
                st.line_chart(df.assign(year=df["year"].astype(str)), x="year", y=num[0])
            for m in res["plan"]["metrics"]:
                st.caption(f"**{m}** : {ctx['meta']['metrics'][m]['comment']}")
        if res["sql"]:
            with st.expander("Voir le SQL"):
                st.code(res["sql"], language="sql")
