# -*- coding: utf-8 -*-
"""
fleet_core.py
=============
Núcleo de regras de negócio do Sistema de Gestão de Manutenção e Frota.

Este módulo é 100% independente do Streamlit / banco de dados, para que
possa ser testado isoladamente (veja a seção de testes ao final do arquivo).

Contém:
    - Normalização (fuzzy grouping) de "Tipo de Chassi"
    - Parsers robustos para os dois formatos de CSV do sistema legado
      (cadastro de veículos e relatório de abastecimento/hodômetro)
    - Motor de regras (idade do veículo, status de manutenção, ranking)
    - Lógica de progressão do ciclo de revisões
"""

from __future__ import annotations

import csv
import io
import re
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional


# ---------------------------------------------------------------------------
# 1. NORMALIZAÇÃO DE TIPO DE CHASSI (FUZZY GROUPING)
# ---------------------------------------------------------------------------

# Tokens de "versão/variante" que não devem influenciar o agrupamento por
# família de chassi. Ex.: "LO-916" e "LO-916 EURO VI" -> mesma família.
_SUFFIX_TOKENS = {
    "EURO", "VI", "V", "IV", "III", "II", "I", "EUROV", "EUROVI",
}


def normalize_chassis(raw: str) -> tuple[str, str]:
    """Normaliza uma string de "Tipo de Chassi" para permitir o agrupamento
    (fuzzy matching) de variações do mesmo modelo de chassi.

    Estratégia:
        1. Uppercase + colapso de espaços.
        2. Remoção de tokens de variante/motorização no final da string
           (ex.: "EURO", "VI", "V" ...), que normalmente indicam apenas a
           motorização/normativa de emissão do mesmo chassi físico.
        3. Geração de uma "chave" (somente alfanumérico, sem espaços/hífens)
           usada para AGRUPAR (ex.: "LO-916" e "LO916" -> "LO916").
        4. Um "rótulo canônico" (mais legível, com hífen/espacamento original
           do primeiro token relevante) é devolvido para exibição na UI.

    Retorna:
        (chave_normalizada, rotulo_canonico)

    Exemplos:
        "LO-916"            -> ("LO916", "LO-916")
        "LO916"             -> ("LO916", "LO916")
        "LO-916 EURO VI"    -> ("LO916", "LO-916")
        "OF-1519R/60"       -> ("OF1519R60", "OF-1519R/60")
        "OF 1519R/60 EURO VI" -> ("OF1519R60", "OF 1519R/60")
    """
    if not raw:
        return "", ""

    s = raw.upper().strip()
    s = re.sub(r"\s+", " ", s)

    tokens = s.split(" ")
    # remove tokens de sufixo (variante/normativa) no final da string
    while len(tokens) > 1 and tokens[-1] in _SUFFIX_TOKENS:
        tokens.pop()

    canonical_label = " ".join(tokens).strip()
    if not canonical_label:
        canonical_label = s

    key = re.sub(r"[^A-Z0-9]", "", canonical_label)
    return key, canonical_label


# ---------------------------------------------------------------------------
# 2. PARSER: CADASTRO DE VEÍCULOS (CSV "achatado", separador ';')
# ---------------------------------------------------------------------------

@dataclass
class VeiculoCadastro:
    numero_ordem: str
    tipo_chassi_raw: str
    tipo_chassi_key: str
    tipo_chassi_label: str
    ano_chassis: Optional[int]
    local: str


def _read_text_any_encoding(file_like) -> str:
    """Lê um arquivo (path str, bytes ou file-like) tentando utf-8-sig e,
    em caso de falha, latin-1 (comum em exports de sistemas legados
    brasileiros como o utilizado neste projeto)."""
    if isinstance(file_like, (bytes, bytearray)):
        raw = bytes(file_like)
    elif isinstance(file_like, str):
        with open(file_like, "rb") as fh:
            raw = fh.read()
    else:
        # file-like (ex.: UploadedFile do Streamlit)
        raw = file_like.read()
        if isinstance(raw, str):
            return raw

    for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("latin-1", errors="replace")


def parse_cadastro_csv(file_like) -> list[VeiculoCadastro]:
    """Faz o parse do CSV de cadastro de veículos.

    Formato esperado (separador ';'):
        Número Ordem;Tipo Chassi;Número Ano Chassi;Local

    O parser é tolerante a nomes de coluna diferentes (procura pela posição
    quando os nomes exatos não são encontrados) e a variações de
    maiúsculas/acentuação no cabeçalho.
    """
    text = _read_text_any_encoding(file_like)
    reader = csv.reader(io.StringIO(text), delimiter=";")
    rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        return []

    header = [c.strip().lower() for c in rows[0]]

    def find_col(*names) -> int:
        for name in names:
            for i, h in enumerate(header):
                if name in h:
                    return i
        return -1

    idx_ordem = find_col("número ordem", "numero ordem", "prefixo", "placa", "id_veiculo", "id veiculo")
    idx_chassi = find_col("tipo chassi", "tipo_chassi")
    idx_ano = find_col("ano chassis", "ano_chassis", "número ano", "numero ano")
    idx_local = find_col("local", "unidade")

    # fallback posicional se algo não foi encontrado
    if idx_ordem == -1:
        idx_ordem = 0
    if idx_chassi == -1:
        idx_chassi = 1
    if idx_ano == -1:
        idx_ano = 2
    if idx_local == -1:
        idx_local = 3

    out: list[VeiculoCadastro] = []
    for row in rows[1:]:
        if len(row) <= max(idx_ordem, idx_chassi):
            continue
        numero_ordem = row[idx_ordem].strip().upper()
        if not numero_ordem:
            continue
        chassi_raw = row[idx_chassi].strip() if idx_chassi < len(row) else ""
        ano_raw = row[idx_ano].strip() if 0 <= idx_ano < len(row) else ""
        local = row[idx_local].strip() if 0 <= idx_local < len(row) else ""

        ano: Optional[int]
        m = re.search(r"(\d{4})", ano_raw)
        ano = int(m.group(1)) if m else None

        key, label = normalize_chassis(chassi_raw)
        out.append(
            VeiculoCadastro(
                numero_ordem=numero_ordem,
                tipo_chassi_raw=chassi_raw,
                tipo_chassi_key=key,
                tipo_chassi_label=label,
                ano_chassis=ano,
                local=local,
            )
        )
    return out


# ---------------------------------------------------------------------------
# 3. PARSER: RELATÓRIO DE ABASTECIMENTO (formato de relatório, não é um CSV
#    tabular simples: é dividido em blocos por veículo, com linhas de
#    metadados no topo, um cabeçalho de colunas repetido por veículo, N
#    linhas de leituras de hodômetro e uma linha de "Total Veículo").
# ---------------------------------------------------------------------------

_VEICULO_RE = re.compile(
    r"Ve[íi]culo\s*:\s*([0-9A-Za-z/\-]+)\s+Tipo de Chassi:\s*(.*?)\s+Tipo de Motor:",
    re.IGNORECASE,
)


def _parse_brl_number(value: str) -> Optional[float]:
    """Converte um número no formato brasileiro ("1.234,56" ou "1.234") em
    float. Retorna None se não for possível converter."""
    v = value.strip().strip('"').strip()
    if not v or v in {"-", "  "}:
        return None
    v = v.replace(".", "").replace(",", ".")
    try:
        return float(v)
    except ValueError:
        return None


def _filtrar_outlier_km(leituras: list[tuple[str, float]]) -> tuple[Optional[float], Optional[str]]:
    """Determina o maior valor de KM plausível dentre uma lista de leituras
    de hodômetro (data, km), descartando outliers grosseiros comuns em
    relatórios de abastecimento reais (erro de digitação, sensor com
    glitch, veículos "de apoio" sem hodômetro real, etc.).

    Método: filtro de Tukey (IQR) com fator k=3 ("far out"), calculado sobre
    a distribuição das leituras do próprio veículo. Isso permite crescimento
    real de KM ao longo do período do relatório sem descartar leituras
    válidas, mas remove saltos absurdos (ex.: hodômetro pulando de ~257.000
    para 2.155.451 em uma única leitura).
    """
    valores = sorted(v for _, v in leituras if v is not None and v > 0)
    if not valores:
        return None, None

    n = len(valores)
    if n >= 4:
        q1 = valores[n // 4]
        q3 = valores[(3 * n) // 4]
        iqr = q3 - q1
        limite_superior = q3 + 3 * iqr if iqr > 0 else q3 * 1.5 + 500
    else:
        mediana = statistics.median(valores)
        limite_superior = mediana * 1.5 + 500

    validos = [(d, v) for d, v in leituras if v is not None and 0 < v <= limite_superior]
    if not validos:
        validos = [(d, v) for d, v in leituras if v is not None and v > 0]
    if not validos:
        return None, None

    data_max, km_max = max(validos, key=lambda x: x[1])
    return km_max, data_max


@dataclass
class LeituraAbastecimento:
    id_relatorio: str          # ex.: "001/02510"
    tipo_chassi_raw: str
    km_atual: Optional[float]
    data_leitura: Optional[str]
    n_leituras: int


def parse_abastecimento_csv(file_like) -> dict[str, LeituraAbastecimento]:
    """Faz o parse do relatório de abastecimento (formato de relatório
    tabular exportado por sistema legado — NÃO é um CSV tabular simples).

    Para cada veículo, identifica o bloco correspondente (delimitado pela
    linha "Veículo : <id> ... Tipo de Chassi: <chassi> ...") e extrai todas
    as leituras de "Hod. Atual", determinando o maior KM plausível via
    `_filtrar_outlier_km`.

    Retorna um dicionário {id_relatorio: LeituraAbastecimento}.
    """
    text = _read_text_any_encoding(file_like)

    leituras_por_veiculo: dict[str, dict] = {}
    current_id: Optional[str] = None

    for line in text.splitlines():
        m = _VEICULO_RE.search(line)
        if m:
            current_id = m.group(1).strip().upper()
            chassi = m.group(2).strip()
            leituras_por_veiculo.setdefault(
                current_id, {"tipo_chassi_raw": chassi, "leituras": []}
            )
            continue

        if line.startswith("Total Veículo") or line.startswith("Total Veiculo"):
            current_id = None
            continue

        if current_id and line.strip().startswith('"'):
            parts = [p.strip().strip('"').strip() for p in line.split(";")]
            if len(parts) >= 3:
                data_str, _hod_ant, hod_atual = parts[0], parts[1], parts[2]
                km_val = _parse_brl_number(hod_atual)
                if km_val is not None and km_val > 0:
                    leituras_por_veiculo[current_id]["leituras"].append(
                        (data_str.strip(), km_val)
                    )

    resultado: dict[str, LeituraAbastecimento] = {}
    for vid, info in leituras_por_veiculo.items():
        km_max, data_max = _filtrar_outlier_km(info["leituras"])
        resultado[vid] = LeituraAbastecimento(
            id_relatorio=vid,
            tipo_chassi_raw=info["tipo_chassi_raw"],
            km_atual=km_max,
            data_leitura=data_max,
            n_leituras=len(info["leituras"]),
        )
    return resultado


def match_abastecimento_id(numero_ordem: str, id_relatorio: str) -> bool:
    """Compara um `numero_ordem` do cadastro com um `id_relatorio` do
    relatório de abastecimento (formato "<filial>/<numero>"), tolerando
    zeros à esquerda (ex.: cadastro "4132" == relatório "001/04132")."""
    sufixo = id_relatorio.split("/")[-1].strip().upper()
    numero_ordem = numero_ordem.strip().upper()
    if sufixo == numero_ordem:
        return True
    if sufixo.lstrip("0") == numero_ordem.lstrip("0") and (sufixo.lstrip("0") or numero_ordem.lstrip("0")):
        return True
    return False


def build_km_lookup(leituras: dict[str, LeituraAbastecimento]) -> dict[str, LeituraAbastecimento]:
    """Reindexação por sufixo numérico (sem zeros à esquerda) para permitir
    um cruzamento O(1) com o cadastro de veículos."""
    lookup: dict[str, LeituraAbastecimento] = {}
    for vid, leitura in leituras.items():
        sufixo = vid.split("/")[-1].strip().upper()
        lookup[sufixo] = leitura
        lookup[sufixo.lstrip("0") or "0"] = leitura
    return lookup


def find_km_for_vehicle(numero_ordem: str, lookup: dict[str, LeituraAbastecimento]) -> Optional[LeituraAbastecimento]:
    numero_ordem = numero_ordem.strip().upper()
    if numero_ordem in lookup:
        return lookup[numero_ordem]
    stripped = numero_ordem.lstrip("0") or "0"
    return lookup.get(stripped)


# ---------------------------------------------------------------------------
# 4. MOTOR DE REGRAS: IDADE, STATUS E RANKING
# ---------------------------------------------------------------------------

STATUS_OK = "OK"
STATUS_ATENCAO = "ATENÇÃO"
STATUS_CRITICO = "CRÍTICO"
STATUS_SEM_CRITERIO = "SEM CRITÉRIO"
STATUS_DESATIVADO_TEMPO = "DESATIVADO POR TEMPO"
STATUS_DESATIVADO_KM = "DESATIVADO POR KM"
STATUS_DESATIVADO_MANUAL = "DESATIVADO MANUALMENTE"

# limiares (percentual do plano de KM / tempo ativo máximo) para acender o alerta amarelo
LIMIAR_ATENCAO = 0.90

STATUS_COLOR = {
    STATUS_OK: "🟢",
    STATUS_ATENCAO: "🟡",
    STATUS_CRITICO: "🔴",
    STATUS_SEM_CRITERIO: "🔵",
    STATUS_DESATIVADO_TEMPO: "⚪",
    STATUS_DESATIVADO_KM: "⚪",
    STATUS_DESATIVADO_MANUAL: "⚪",
}


def calc_idade_anos(ano_chassis: Optional[int], hoje: Optional[date] = None) -> Optional[float]:
    """Calcula a idade aproximada do veículo, em anos, a partir do ano do
    chassi. Assume 1º de janeiro do ano informado como data de referência
    (não há mês/dia disponível na fonte de dados)."""
    if not ano_chassis:
        return None
    hoje = hoje or date.today()
    referencia = date(ano_chassis, 1, 1)
    dias = (hoje - referencia).days
    return dias / 365.25


@dataclass
class AvaliacaoStatus:
    status: str
    motivo: str
    percentual_km: Optional[float]      # km_atual / meta_km (>1 = vencido)
    percentual_tempo: Optional[float]   # idade / tempo_max (>1 = vencido)
    percentual_urgencia: float          # max(percentual_km, percentual_tempo) -> usado para ranking
    km_restante: Optional[float]
    tempo_restante_anos: Optional[float]


def avaliar_status(
    *,
    ano_chassis: Optional[int],
    km_atual: Optional[float],
    proxima_meta_km: Optional[float],
    plano_km: Optional[float],
    tempo_ativo_meses: Optional[int],
    km_limite_desativacao: Optional[float] = None,
    desativado_manual: bool = False,
    hoje: Optional[date] = None,
) -> AvaliacaoStatus:
    """Avalia o status de manutenção/vencimento de um veículo segundo os
    critérios cadastrados para seu tipo de chassi.

    Regras (nesta ordem de prioridade):
        1. Desativação manual sempre prevalece.
        2. Sem critério cadastrado para o tipo de chassi -> "SEM CRITÉRIO".
        3. Idade do veículo > tempo ativo máximo -> "DESATIVADO POR TEMPO".
        4. (Opcional) KM atual > limite absoluto de desativação -> "DESATIVADO POR KM".
        5. Caso contrário, compara-se o percentual consumido do plano de KM
           (km_atual / próxima meta) e do tempo ativo máximo (idade / tempo
           máximo). O maior dos dois percentuais define o status:
               >= 100%           -> CRÍTICO (revisão vencida)
               >= 90% e < 100%   -> ATENÇÃO
               < 90%             -> OK
    """
    if desativado_manual:
        return AvaliacaoStatus(STATUS_DESATIVADO_MANUAL, "Desativado manualmente pelo operador.", None, None, 1.0, None, None)

    if not plano_km or not tempo_ativo_meses:
        return AvaliacaoStatus(STATUS_SEM_CRITERIO, "Nenhum critério cadastrado para este tipo de chassi.", None, None, 0.0, None, None)

    idade = calc_idade_anos(ano_chassis, hoje)
    tempo_max_anos = tempo_ativo_meses / 12.0

    if idade is not None and idade > tempo_max_anos:
        return AvaliacaoStatus(
            STATUS_DESATIVADO_TEMPO,
            f"Veículo ativo há {idade:.1f} anos, acima do limite de {tempo_max_anos:.1f} anos definido para este chassi.",
            None,
            idade / tempo_max_anos if tempo_max_anos else None,
            1.0,
            None,
            0.0,
        )

    if km_limite_desativacao and km_atual is not None and km_atual > km_limite_desativacao:
        return AvaliacaoStatus(
            STATUS_DESATIVADO_KM,
            f"KM atual ({km_atual:,.0f}) ultrapassou o limite de desativação ({km_limite_desativacao:,.0f}).".replace(",", "."),
            km_atual / km_limite_desativacao,
            None,
            1.0,
            0.0,
            None,
        )

    meta = proxima_meta_km or plano_km
    perc_km = (km_atual / meta) if (km_atual is not None and meta) else None
    perc_tempo = (idade / tempo_max_anos) if (idade is not None and tempo_max_anos) else None

    candidatos = [p for p in (perc_km, perc_tempo) if p is not None]
    urgencia = max(candidatos) if candidatos else 0.0

    km_restante = (meta - km_atual) if (km_atual is not None and meta) else None
    tempo_restante = (tempo_max_anos - idade) if idade is not None else None

    if urgencia >= 1.0:
        motivo = "Revisão vencida"
        if perc_km is not None and perc_km >= 1.0:
            motivo += f" — KM atual ({km_atual:,.0f}) atingiu/ultrapassou a meta de {meta:,.0f} km.".replace(",", ".")
        if perc_tempo is not None and perc_tempo >= 1.0:
            motivo += " — tempo ativo próximo do limite máximo."
        return AvaliacaoStatus(STATUS_CRITICO, motivo, perc_km, perc_tempo, urgencia, km_restante, tempo_restante)

    if urgencia >= LIMIAR_ATENCAO:
        motivo = f"Aproximando-se do limite ({urgencia * 100:.0f}% do plano consumido)."
        return AvaliacaoStatus(STATUS_ATENCAO, motivo, perc_km, perc_tempo, urgencia, km_restante, tempo_restante)

    motivo = "Dentro dos parâmetros normais."
    return AvaliacaoStatus(STATUS_OK, motivo, perc_km, perc_tempo, urgencia, km_restante, tempo_restante)


def enrich_vehicles(veiculos: list[dict], criterios_by_key: dict[str, dict], hoje: Optional[date] = None) -> list[dict]:
    """Recebe a lista "crua" de veículos (linhas do banco, como dict) e o
    dicionário de critérios indexado por `tipo_chassi_key`, devolvendo uma
    nova lista de dicts enriquecidos com o resultado da avaliação de status
    (`status`, `motivo_status`, `percentual_urgencia`, `km_restante`,
    `tempo_restante_anos`, `criterio`, `meta_km_efetiva`).

    Função pura — não acessa o banco de dados — para facilitar testes e
    reutilização entre as páginas do Streamlit.
    """
    enriquecidos = []
    for v in veiculos:
        criterio = criterios_by_key.get(v.get("tipo_chassi_key"))
        avaliacao = avaliar_status(
            ano_chassis=v.get("ano_chassis"),
            km_atual=v.get("km_atual"),
            proxima_meta_km=v.get("proxima_meta_km"),
            plano_km=criterio["plano_km"] if criterio else None,
            tempo_ativo_meses=criterio["tempo_ativo_meses"] if criterio else None,
            km_limite_desativacao=criterio.get("km_limite_desativacao") if criterio else None,
            desativado_manual=bool(v.get("desativado_manual")),
            hoje=hoje,
        )
        v2 = dict(v)
        v2["status"] = avaliacao.status
        v2["status_icone"] = STATUS_COLOR.get(avaliacao.status, "")
        v2["motivo_status"] = avaliacao.motivo
        v2["percentual_urgencia"] = avaliacao.percentual_urgencia
        v2["percentual_km"] = avaliacao.percentual_km
        v2["percentual_tempo"] = avaliacao.percentual_tempo
        v2["km_restante"] = avaliacao.km_restante
        v2["tempo_restante_anos"] = avaliacao.tempo_restante_anos
        v2["criterio"] = criterio
        v2["meta_km_efetiva"] = v.get("proxima_meta_km") or (criterio["plano_km"] if criterio else None)
        v2["idade_anos"] = calc_idade_anos(v.get("ano_chassis"), hoje)
        enriquecidos.append(v2)
    return enriquecidos


def proxima_meta_apos_revisao(meta_atual: Optional[float], plano_km: float) -> float:
    """Calcula a próxima meta de KM do plano de manutenção após a
    confirmação de uma revisão.

    Exemplo do enunciado: revisão de 30.000 km confirmada -> próxima meta
    passa a ser 60.000 km, depois 90.000 km, e assim sucessivamente.

    Sempre avança em múltiplos de `plano_km`, mesmo que a meta anterior
    esteja desatualizada (ex.: veículo pulou uma revisão), garantindo que a
    nova meta seja sempre estritamente maior que a meta atual.
    """
    if not meta_atual or meta_atual <= 0:
        return plano_km
    proxima = meta_atual + plano_km
    return proxima
