# -*- coding: utf-8 -*-
"""Página de Ranking de Veículos Próximos do Vencimento + Baixa de Revisão."""

from datetime import date

import pandas as pd
import streamlit as st

import db
import fleet_core as fc

st.set_page_config(page_title="Ranking de Vencimento", page_icon="🏆", layout="wide")
db.init_db()

st.title("🏆 Ranking de Veículos Próximos do Vencimento")
st.caption(
    "Ordenado pelos veículos mais próximos (ou já além) do limite de KM ou de tempo ativo."
)


@st.dialog("✅ Confirmar Revisão Executada")
def dialog_confirmar_revisao(veiculo: dict):
    st.markdown(f"**Veículo:** `{veiculo['numero_ordem']}` — {veiculo['tipo_chassi_label']}")
    st.markdown(f"**Local:** {veiculo['local']}")
    st.markdown(
        f"**KM atual:** {veiculo['km_atual']:,.0f} km".replace(",", ".")
        if veiculo["km_atual"] is not None else "**KM atual:** não informado"
    )
    meta_atual = veiculo["meta_km_efetiva"]
    if meta_atual:
        st.markdown(f"**Meta de revisão atual:** {meta_atual:,.0f} km".replace(",", "."))

    with st.form("form_revisao"):
        nome_responsavel = st.text_input("Nome Completo do Responsável *")
        numero_nf = st.text_input("Número da Nota Fiscal (NF) *")
        data_revisao = st.date_input("Data da Revisão", value=date.today())
        confirmar = st.form_submit_button("✅ Confirmar Revisão", type="primary")

        if confirmar:
            if not nome_responsavel.strip() or not numero_nf.strip():
                st.error("Nome do responsável e número da NF são obrigatórios.")
            else:
                plano_km = veiculo["criterio"]["plano_km"] if veiculo["criterio"] else None
                nova_meta = (
                    fc.proxima_meta_apos_revisao(meta_atual, plano_km)
                    if plano_km else None
                )
                db.registrar_revisao(
                    veiculo_id=veiculo["id"],
                    meta_km=meta_atual,
                    km_no_momento=veiculo["km_atual"],
                    responsavel=nome_responsavel.strip(),
                    numero_nf=numero_nf.strip(),
                    data_revisao=str(data_revisao),
                )
                if nova_meta:
                    db.set_proxima_meta(veiculo["id"], nova_meta)
                st.session_state["_flash"] = (
                    f"Revisão de {veiculo['numero_ordem']} confirmada! "
                    + (f"Próxima meta: {nova_meta:,.0f} km.".replace(",", ".") if nova_meta else "")
                )
                st.rerun()


if msg := st.session_state.pop("_flash", None):
    st.success(msg)

locais = ["Todos"] + db.list_locais()
local_selecionado = st.selectbox("📍 Local / Unidade", locais)

incluir_desativados = st.checkbox("Incluir veículos desativados no ranking", value=False)

veiculos = db.list_veiculos(local_selecionado if local_selecionado != "Todos" else None)
criterios = {c["tipo_chassi_key"]: c for c in db.list_criterios()}
dados = fc.enrich_vehicles(veiculos, criterios, hoje=date.today())

if not incluir_desativados:
    dados = [
        v for v in dados
        if v["status"] not in (fc.STATUS_DESATIVADO_TEMPO, fc.STATUS_DESATIVADO_KM, fc.STATUS_DESATIVADO_MANUAL)
    ]

# apenas veículos com critério (ranking de vencimento não faz sentido sem critério)
com_criterio = [v for v in dados if v["criterio"] is not None]
sem_criterio = [v for v in dados if v["criterio"] is None]

com_criterio.sort(key=lambda v: v["percentual_urgencia"], reverse=True)

st.divider()

if not com_criterio:
    st.info("Nenhum veículo com critério cadastrado para exibir no ranking.")
else:
    for v in com_criterio:
        with st.container(border=True):
            col_info, col_metric, col_action = st.columns([3, 2, 1.3])
            with col_info:
                st.markdown(f"### {v['status_icone']} `{v['numero_ordem']}` — {v['tipo_chassi_label']}")
                st.caption(f"📍 {v['local']}  •  Ano: {v['ano_chassis'] or '—'}  •  Status: **{v['status']}**")
                st.caption(v["motivo_status"])
            with col_metric:
                km_txt = f"{v['km_atual']:,.0f} km".replace(",", ".") if v["km_atual"] is not None else "sem leitura"
                meta_txt = f"{v['meta_km_efetiva']:,.0f} km".replace(",", ".") if v["meta_km_efetiva"] else "—"
                st.metric("KM atual / Meta", km_txt, delta=f"meta: {meta_txt}", delta_color="off")
                progresso = min(max(v["percentual_urgencia"], 0.0), 1.5) / 1.5
                st.progress(progresso, text=f"{v['percentual_urgencia'] * 100:.0f}% do plano consumido")
            with col_action:
                st.write("")
                if st.button("📝 Confirmar Revisão", key=f"btn_rev_{v['id']}", use_container_width=True):
                    dialog_confirmar_revisao(v)

    st.divider()

if sem_criterio:
    with st.expander(f"🔵 {len(sem_criterio)} veículo(s) sem critério cadastrado (fora do ranking)"):
        df = pd.DataFrame([
            {"Nº Ordem": v["numero_ordem"], "Tipo Chassi": v["tipo_chassi_label"], "Local": v["local"]}
            for v in sem_criterio
        ])
        st.dataframe(df, use_container_width=True, hide_index=True)
