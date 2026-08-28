# -*- coding: utf-8 -*-
"""
app.py — Página inicial (Dashboard + Importação de Dados)
Sistema de Gestão de Manutenção, Vencimento e Desativação de Veículos
"""

from datetime import date

import pandas as pd
import streamlit as st

import db
import fleet_core as fc

st.set_page_config(
    page_title="Gestão de Frota — Dashboard",
    page_icon="🚌",
    layout="wide",
)

db.init_db()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@st.cache_data(ttl=30)
def carregar_dados_enriquecidos(local: str | None = None):
    veiculos = db.list_veiculos(local)
    criterios = {c["tipo_chassi_key"]: c for c in db.list_criterios()}
    return fc.enrich_vehicles(veiculos, criterios, hoje=date.today())


def limpar_cache():
    carregar_dados_enriquecidos.clear()


# ---------------------------------------------------------------------------
# Cabeçalho
# ---------------------------------------------------------------------------

st.title("🚌 Sistema de Gestão de Frota")
st.caption(
    "Manutenção, Controle de Vencimento e Desativação de Veículos — "
    "integrado ao cadastro de frota e ao histórico de abastecimento."
)

if msg := st.session_state.pop("_flash_import", None):
    st.success(msg)

with st.expander("📥 Importar / Atualizar Base de Dados", expanded=not db.list_veiculos()):
    st.markdown(
        "Envie os dois arquivos-fonte para carregar ou atualizar a base. "
        "A importação é **incremental**: veículos já cadastrados têm seus dados "
        "(tipo de chassi, ano, local, KM) atualizados, mas critérios, metas de "
        "revisão e histórico permanecem preservados."
    )
    col1, col2 = st.columns(2)
    with col1:
        arq_cadastro = st.file_uploader(
            "Cadastro de Veículos (.csv)", type=["csv"], key="up_cadastro",
            help="Colunas esperadas: Número Ordem; Tipo Chassi; Número Ano Chassi; Local",
        )
    with col2:
        arq_abastecimento = st.file_uploader(
            "Histórico de Abastecimento (.csv)", type=["csv"], key="up_abastecimento",
            help="Relatório de abastecimento com leituras de hodômetro por veículo.",
        )

    usar_exemplo = st.checkbox(
        "Usar arquivos de exemplo incluídos no sistema (sample_data/)",
        value=False,
    )

    if st.button("⚙️ Processar arquivos e atualizar base", type="primary"):
        try:
            if usar_exemplo:
                cadastro_src = "sample_data/cadastro_veiculos.csv"
                abastecimento_src = "sample_data/abastecimento.csv"
            else:
                cadastro_src = arq_cadastro
                abastecimento_src = arq_abastecimento

            if not cadastro_src:
                st.error("Envie ao menos o arquivo de Cadastro de Veículos (ou marque a opção de exemplo).")
            else:
                veiculos_cad = fc.parse_cadastro_csv(cadastro_src)

                lookup_km = {}
                n_abastecimento = 0
                if abastecimento_src:
                    leituras = fc.parse_abastecimento_csv(abastecimento_src)
                    lookup_km = fc.build_km_lookup(leituras)
                    n_abastecimento = len(leituras)

                matched = 0
                for v in veiculos_cad:
                    leitura = fc.find_km_for_vehicle(v.numero_ordem, lookup_km) if lookup_km else None
                    if leitura:
                        matched += 1
                    db.upsert_veiculo(
                        numero_ordem=v.numero_ordem,
                        tipo_chassi_raw=v.tipo_chassi_raw,
                        tipo_chassi_key=v.tipo_chassi_key,
                        tipo_chassi_label=v.tipo_chassi_label,
                        ano_chassis=v.ano_chassis,
                        local=v.local,
                        km_atual=leitura.km_atual if leitura else None,
                        data_leitura_km=leitura.data_leitura if leitura else None,
                    )

                limpar_cache()
                msg = f"✅ Base atualizada: **{len(veiculos_cad)}** veículos processados do cadastro."
                if abastecimento_src:
                    msg += (
                        f"\n\n📊 Relatório de abastecimento: **{n_abastecimento}** veículos com leituras. "
                        f"**{matched}** cruzados com sucesso com o cadastro "
                        f"({matched / len(veiculos_cad):.0%} de cobertura)."
                    )
                st.session_state["_flash_import"] = msg
                st.rerun()
        except Exception as e:
            st.error(f"Erro ao processar os arquivos: {e}")

# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

todos_veiculos = db.list_veiculos()

if not todos_veiculos:
    st.info("Nenhum veículo cadastrado ainda. Importe os arquivos acima para começar.")
    st.stop()

locais = ["Todos"] + db.list_locais()
local_selecionado = st.selectbox("📍 Filtrar por Local / Unidade", locais, key="dash_local")

dados = carregar_dados_enriquecidos(local_selecionado if local_selecionado != "Todos" else None)

status_count = pd.Series([v["status"] for v in dados]).value_counts()

def n(status):
    return int(status_count.get(status, 0))

ativos = n(fc.STATUS_OK) + n(fc.STATUS_ATENCAO) + n(fc.STATUS_CRITICO) + n(fc.STATUS_SEM_CRITERIO)
desativados = n(fc.STATUS_DESATIVADO_TEMPO) + n(fc.STATUS_DESATIVADO_KM) + n(fc.STATUS_DESATIVADO_MANUAL)

st.divider()
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("🟢 Ativos (OK)", n(fc.STATUS_OK))
c2.metric("🟡 Em Atenção", n(fc.STATUS_ATENCAO))
c3.metric("🔴 Críticos / Vencidos", n(fc.STATUS_CRITICO))
c4.metric("⚪ Desativados", desativados)
c5.metric("🔵 Sem Critério", n(fc.STATUS_SEM_CRITERIO))

st.divider()

col_a, col_b = st.columns([1, 1])
with col_a:
    st.subheader("Distribuição de Status")
    df_status = status_count.rename_axis("status").reset_index(name="quantidade")
    st.bar_chart(df_status.set_index("status"))

with col_b:
    st.subheader("Frota por Local")
    df_local = pd.DataFrame(dados)
    if not df_local.empty:
        contagem_local = df_local.groupby("local").size().sort_values(ascending=False)
        st.bar_chart(contagem_local)

st.divider()
st.subheader("⚠️ Veículos que exigem atenção imediata")
criticos = [v for v in dados if v["status"] in (fc.STATUS_CRITICO, fc.STATUS_ATENCAO)]
criticos.sort(key=lambda v: v["percentual_urgencia"], reverse=True)

if criticos:
    tabela = pd.DataFrame([
        {
            "Status": f"{v['status_icone']} {v['status']}",
            "Nº Ordem": v["numero_ordem"],
            "Tipo Chassi": v["tipo_chassi_label"],
            "Local": v["local"],
            "KM Atual": v["km_atual"],
            "Meta KM": v["meta_km_efetiva"],
            "% Consumido": f"{v['percentual_urgencia'] * 100:.0f}%",
        }
        for v in criticos[:15]
    ])
    st.dataframe(tabela, use_container_width=True, hide_index=True)
    st.caption("Veja a página **🏆 Ranking** para o detalhamento completo e para confirmar revisões.")
else:
    st.success("Nenhum veículo em atenção ou crítico no momento. 🎉")

st.divider()
if not db.list_criterios():
    st.warning(
        "⚠️ Nenhum critério de manutenção foi cadastrado ainda. "
        "Acesse a página **📋 Critérios** para definir o plano de KM e o tempo "
        "ativo máximo por tipo de chassi — sem isso, os veículos ficam com "
        "status **SEM CRITÉRIO** e não são avaliados."
    )
