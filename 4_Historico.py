# -*- coding: utf-8 -*-
"""Página de Histórico Geral de Revisões."""

import pandas as pd
import streamlit as st

import db

st.set_page_config(page_title="Histórico de Revisões", page_icon="🕘", layout="wide")
db.init_db()

st.title("🕘 Histórico Geral de Revisões")

revisoes = db.list_revisoes()

if not revisoes:
    st.info("Nenhuma revisão foi registrada ainda. Use a página **🏆 Ranking** para confirmar revisões.")
    st.stop()

busca = st.text_input("🔎 Buscar por Nº de Ordem, Responsável ou NF")

filtradas = revisoes
if busca:
    b = busca.strip().upper()
    filtradas = [
        r for r in revisoes
        if b in r["numero_ordem"].upper() or b in r["responsavel"].upper() or b in r["numero_nf"].upper()
    ]

st.caption(f"{len(filtradas)} de {len(revisoes)} revisões exibidas.")

df = pd.DataFrame([
    {
        "Data da Revisão": r["data_revisao"],
        "Nº Ordem": r["numero_ordem"],
        "Tipo de Chassi": r["tipo_chassi_label"],
        "Meta KM": f"{r['meta_km']:,.0f}".replace(",", ".") if r["meta_km"] else "—",
        "KM no momento": f"{r['km_no_momento']:,.0f}".replace(",", ".") if r["km_no_momento"] else "—",
        "Responsável": r["responsavel"],
        "Nota Fiscal": r["numero_nf"],
        "Registrado em": r["criado_em"],
    }
    for r in filtradas
])
st.dataframe(df, use_container_width=True, hide_index=True, height=500)

csv = df.to_csv(index=False).encode("utf-8-sig")
st.download_button("⬇️ Exportar CSV", data=csv, file_name="historico_revisoes.csv", mime="text/csv")
