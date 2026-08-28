# -*- coding: utf-8 -*-
"""Página de listagem completa de veículos, com filtros e controle manual."""

from datetime import date

import pandas as pd
import streamlit as st

import db
import fleet_core as fc

st.set_page_config(page_title="Veículos", page_icon="🚚", layout="wide")
db.init_db()

st.title("🚚 Todos os Veículos")

veiculos = db.list_veiculos()
if not veiculos:
    st.info("Nenhum veículo cadastrado ainda.")
    st.stop()

criterios = {c["tipo_chassi_key"]: c for c in db.list_criterios()}
dados = fc.enrich_vehicles(veiculos, criterios, hoje=date.today())

# ---------------------------------------------------------------------------
# Filtros
# ---------------------------------------------------------------------------

col1, col2, col3 = st.columns(3)
with col1:
    locais = ["Todos"] + db.list_locais()
    f_local = st.selectbox("📍 Local", locais)
with col2:
    status_opcoes = ["Todos"] + sorted({v["status"] for v in dados})
    f_status = st.selectbox("Status", status_opcoes)
with col3:
    tipos = ["Todos"] + sorted({v["tipo_chassi_label"] for v in dados})
    f_tipo = st.selectbox("Tipo de Chassi", tipos)

filtrados = dados
if f_local != "Todos":
    filtrados = [v for v in filtrados if v["local"] == f_local]
if f_status != "Todos":
    filtrados = [v for v in filtrados if v["status"] == f_status]
if f_tipo != "Todos":
    filtrados = [v for v in filtrados if v["tipo_chassi_label"] == f_tipo]

busca = st.text_input("🔎 Buscar por Nº de Ordem")
if busca:
    filtrados = [v for v in filtrados if busca.strip().upper() in v["numero_ordem"]]

st.caption(f"{len(filtrados)} de {len(dados)} veículos exibidos.")

# ---------------------------------------------------------------------------
# Tabela
# ---------------------------------------------------------------------------

df = pd.DataFrame([
    {
        "Status": f"{v['status_icone']} {v['status']}",
        "Nº Ordem": v["numero_ordem"],
        "Tipo de Chassi": v["tipo_chassi_label"],
        "Ano": v["ano_chassis"],
        "Idade (anos)": f"{v['idade_anos']:.1f}" if v["idade_anos"] is not None else "—",
        "Local": v["local"],
        "KM Atual": f"{v['km_atual']:,.0f}".replace(",", ".") if v["km_atual"] is not None else "—",
        "Meta KM": f"{v['meta_km_efetiva']:,.0f}".replace(",", ".") if v["meta_km_efetiva"] else "—",
        "% Plano": f"{v['percentual_urgencia'] * 100:.0f}%" if v["criterio"] else "—",
    }
    for v in filtrados
])
st.dataframe(df, use_container_width=True, hide_index=True, height=420)

st.divider()

# ---------------------------------------------------------------------------
# Detalhe / controle manual de um veículo
# ---------------------------------------------------------------------------

st.subheader("🔧 Detalhe e Controle Manual")

if filtrados:
    opcoes = {v["id"]: f"{v['numero_ordem']} — {v['tipo_chassi_label']}" for v in filtrados}
    veiculo_id = st.selectbox(
        "Selecione um veículo", options=list(opcoes.keys()), format_func=lambda i: opcoes[i]
    )
    v = next(x for x in filtrados if x["id"] == veiculo_id)

    colA, colB, colC = st.columns(3)
    colA.metric("Status", f"{v['status_icone']} {v['status']}")
    colB.metric("KM Atual", f"{v['km_atual']:,.0f}".replace(",", ".") if v["km_atual"] is not None else "—")
    colC.metric("Idade", f"{v['idade_anos']:.1f} anos" if v["idade_anos"] is not None else "—")

    st.caption(v["motivo_status"])

    hist = db.list_revisoes(veiculo_id)
    with st.expander(f"🕘 Histórico de Revisões ({len(hist)})"):
        if hist:
            df_hist = pd.DataFrame([
                {
                    "Data": h["data_revisao"],
                    "Meta KM": h["meta_km"],
                    "KM no momento": h["km_no_momento"],
                    "Responsável": h["responsavel"],
                    "NF": h["numero_nf"],
                }
                for h in hist
            ])
            st.dataframe(df_hist, use_container_width=True, hide_index=True)
        else:
            st.write("Nenhuma revisão registrada para este veículo.")

    st.markdown("##### Desativação Manual")
    desativado = bool(v["desativado_manual"])
    novo_estado = st.toggle(
        "Veículo desativado manualmente (sobrepõe as regras automáticas)",
        value=desativado,
        key=f"toggle_{veiculo_id}",
    )
    if novo_estado != desativado:
        db.set_desativado_manual(veiculo_id, novo_estado)
        st.success("Status manual atualizado.")
        st.rerun()
else:
    st.info("Nenhum veículo corresponde aos filtros selecionados.")
