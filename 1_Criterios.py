# -*- coding: utf-8 -*-
"""Página de Gestão de Critérios (Regras por Tipo de Chassi)."""

import pandas as pd
import streamlit as st

import db
import fleet_core as fc

st.set_page_config(page_title="Critérios de Manutenção", page_icon="📋", layout="wide")
db.init_db()

st.title("📋 Gestão de Critérios (Regras por Tipo de Chassi)")
st.caption(
    "Defina, para cada família de chassi, o plano de KM (intervalo entre "
    "revisões) e o tempo ativo máximo permitido antes da desativação automática."
)

# ---------------------------------------------------------------------------
# Tipos de chassi disponíveis (normalizados a partir do cadastro de veículos)
# ---------------------------------------------------------------------------

veiculos = db.list_veiculos()
tipos_disponiveis = {}
for v in veiculos:
    tipos_disponiveis.setdefault(v["tipo_chassi_key"], v["tipo_chassi_label"])

criterios_existentes = {c["tipo_chassi_key"]: c for c in db.list_criterios()}

if not tipos_disponiveis:
    st.info("Nenhum veículo cadastrado ainda — importe o cadastro na página inicial primeiro.")
    st.stop()

# ---------------------------------------------------------------------------
# Formulário: Adicionar / Editar Critério
# ---------------------------------------------------------------------------

st.subheader("➕ Adicionar Novo Critério")

opcoes_ordenadas = sorted(tipos_disponiveis.items(), key=lambda kv: kv[1])
labels = [f"{label}  {'✅ já configurado' if key in criterios_existentes else ''}".strip()
          for key, label in opcoes_ordenadas]
keys = [key for key, _ in opcoes_ordenadas]

with st.form("form_criterio", clear_on_submit=False):
    idx = st.selectbox(
        "Tipo de Chassi",
        options=range(len(keys)),
        format_func=lambda i: labels[i],
        help="Lista gerada automaticamente a partir da normalização dos tipos de chassi do cadastro. "
             "Variações como 'LO-916' e 'LO-916 EURO VI' já são agrupadas na mesma família.",
    )
    chassi_key = keys[idx]
    chassi_label = opcoes_ordenadas[idx][1]
    existente = criterios_existentes.get(chassi_key)

    col1, col2, col3 = st.columns(3)
    with col1:
        plano_km = st.number_input(
            "Plano de KM (intervalo de revisão)",
            min_value=1000, step=1000,
            value=int(existente["plano_km"]) if existente else 30000,
            help="Intervalo, em KM, entre uma revisão e a próxima (ex.: 30.000 → 60.000 → 90.000 ...).",
        )
    with col2:
        tempo_anos = st.number_input(
            "Tempo Ativo Máximo (anos)",
            min_value=0, step=1,
            value=(existente["tempo_ativo_meses"] // 12) if existente else 10,
        )
    with col3:
        tempo_meses_extra = st.number_input(
            "+ meses",
            min_value=0, max_value=11, step=1,
            value=(existente["tempo_ativo_meses"] % 12) if existente else 0,
        )

    km_limite_desativacao = st.number_input(
        "KM Limite para Desativação Automática (opcional)",
        min_value=0, step=1000,
        value=int(existente["km_limite_desativacao"]) if existente and existente["km_limite_desativacao"] else 0,
        help="Se preenchido (> 0), veículos que ultrapassarem este KM absoluto são "
             "desativados automaticamente por KM, além da desativação por tempo.",
    )

    submitted = st.form_submit_button(
        "💾 Salvar Critério" if not existente else "💾 Atualizar Critério",
        type="primary",
    )
    if submitted:
        tempo_ativo_meses = int(tempo_anos) * 12 + int(tempo_meses_extra)
        if tempo_ativo_meses <= 0:
            st.error("Informe um tempo ativo máximo maior que zero.")
        else:
            db.upsert_criterio(
                tipo_chassi_key=chassi_key,
                tipo_chassi_label=chassi_label,
                plano_km=float(plano_km),
                tempo_ativo_meses=tempo_ativo_meses,
                km_limite_desativacao=float(km_limite_desativacao) if km_limite_desativacao else None,
            )
            st.success(f"Critério para **{chassi_label}** salvo com sucesso.")
            st.rerun()

st.divider()

# ---------------------------------------------------------------------------
# Tabela de critérios existentes (visualizar / excluir)
# ---------------------------------------------------------------------------

st.subheader("📑 Critérios Cadastrados")

criterios = db.list_criterios()
if not criterios:
    st.info("Nenhum critério cadastrado ainda. Use o formulário acima.")
else:
    df = pd.DataFrame([
        {
            "ID": c["id"],
            "Tipo de Chassi": c["tipo_chassi_label"],
            "Plano de KM": f"{c['plano_km']:,.0f}".replace(",", "."),
            "Tempo Ativo Máximo": f"{c['tempo_ativo_meses'] // 12}a {c['tempo_ativo_meses'] % 12}m",
            "Limite KM p/ Desativação": (
                f"{c['km_limite_desativacao']:,.0f}".replace(",", ".") if c["km_limite_desativacao"] else "—"
            ),
            "Nº Veículos Afetados": sum(1 for v in veiculos if v["tipo_chassi_key"] == c["tipo_chassi_key"]),
        }
        for c in criterios
    ])
    st.dataframe(df, use_container_width=True, hide_index=True)

    st.markdown("##### 🗑️ Excluir Critério")
    col1, col2 = st.columns([3, 1])
    with col1:
        opcao_excluir = st.selectbox(
            "Selecione o critério a excluir",
            options=[c["id"] for c in criterios],
            format_func=lambda cid: next(c["tipo_chassi_label"] for c in criterios if c["id"] == cid),
            key="del_criterio_select",
        )
    with col2:
        st.write("")
        st.write("")
        if st.button("Excluir", type="secondary"):
            db.delete_criterio(opcao_excluir)
            st.success("Critério excluído.")
            st.rerun()
