# 🚌 Sistema de Gestão de Frota — Manutenção, Vencimento e Desativação

Aplicação web (Python + Streamlit + SQLite) para:

- Cadastro de **critérios de manutenção** por família de chassi (plano de KM
  e tempo ativo máximo);
- **Desativação automática** de veículos por tempo de uso ou por KM;
- **Ranking** dos veículos mais próximos do vencimento, com baixa de
  revisão (responsável + NF) diretamente pela interface;
- **Progressão automática** do ciclo de revisões (30k → 60k → 90k km ...);
- Importação e normalização (fuzzy matching) dos CSVs de cadastro de
  veículos e de histórico de abastecimento/hodômetro.

---

## 1. Instalação

Requer Python 3.10+.

```bash
# 1. Crie e ative um ambiente virtual (recomendado)
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 2. Instale as dependências
pip install -r requirements.txt
```

## 2. Executando o sistema

```bash
streamlit run app.py
```

O navegador abrirá automaticamente em `http://localhost:8501`. A navegação
entre as páginas fica no menu lateral (gerado automaticamente pelo
Streamlit a partir da pasta `pages/`):

| Página | Descrição |
|---|---|
| **🏠 (app.py)** | Dashboard com KPIs, importação de CSVs e alertas gerais |
| **📋 Critérios** | Cadastro/edição/exclusão de critérios por tipo de chassi |
| **🏆 Ranking** | Ranking de vencimento + confirmação de revisões (NF) |
| **🚚 Veículos** | Listagem completa, filtros e desativação manual |
| **🕘 Histórico** | Histórico geral de revisões executadas |

## 3. Primeiro uso: carregando os dados

Na página inicial, abra o painel **"📥 Importar / Atualizar Base de
Dados"** e envie:

1. **Cadastro de Veículos (.csv)** — colunas esperadas (separador `;`):
   `Número Ordem; Tipo Chassi; Número Ano Chassi; Local`
2. **Histórico de Abastecimento (.csv)** — relatório de abastecimento no
   formato de exportação do sistema legado (blocos por veículo, com
   leituras de hodômetro). Esse arquivo é opcional; sem ele, o KM atual
   fica em branco e apenas o critério de tempo ativo é avaliado.

Marcando a caixa **"Usar arquivos de exemplo incluídos no sistema"** o
sistema carrega os arquivos de demonstração em `sample_data/` (dados reais
fornecidos, anonimização não aplicada — substitua por seus próprios
arquivos em produção).

A importação é **incremental**: rodar novamente atualiza tipo de chassi,
ano, local e KM dos veículos já cadastrados, mas **preserva** critérios,
metas de revisão em andamento e todo o histórico de revisões.

Depois, acesse **📋 Critérios** e cadastre pelo menos um critério (plano de
KM + tempo ativo máximo) para que os veículos comecem a ser avaliados —
sem critério, o veículo fica com status **"SEM CRITÉRIO"**.

## 4. Estrutura do projeto

```
.
├── app.py                  # Dashboard + importação de CSVs
├── fleet_core.py           # Regras de negócio (puro Python, sem Streamlit/DB)
├── db.py                   # Persistência SQLite (CRUD)
├── pages/
│   ├── 1_📋_Criterios.py
│   ├── 2_🏆_Ranking.py
│   ├── 3_🚚_Veiculos.py
│   └── 4_🕘_Historico.py
├── sample_data/
│   ├── cadastro_veiculos.csv
│   └── abastecimento.csv
├── requirements.txt
└── fleet.db                 # criado automaticamente na 1ª execução
```

### `fleet_core.py` — o "motor" do sistema

Módulo isolado, sem dependência de Streamlit ou do banco, para poder ser
testado separadamente. Principais funções:

- **`normalize_chassis(raw)`** — agrupa variações do mesmo chassi (ex.:
  `"LO-916"`, `"LO916"`, `"LO-916 EURO VI"` → família `LO916`). Remove
  tokens de variante/normativa de emissão (`EURO`, `VI`, `V`...) do final
  da string antes de gerar a chave de agrupamento.
- **`parse_cadastro_csv(file)`** — parser tolerante do CSV de cadastro
  (detecta colunas por nome, com fallback posicional; lê `latin-1` /
  `cp1252` automaticamente).
- **`parse_abastecimento_csv(file)`** — parser do relatório de
  abastecimento, que **não é um CSV tabular simples**: é dividido em
  blocos por veículo (`Veículo : <id> ... Tipo de Chassi: <chassi> ...`),
  cada um com N linhas de leituras de hodômetro e uma linha de "Total
  Veículo". O parser identifica os blocos, extrai todas as leituras de
  "Hod. Atual" e aplica `_filtrar_outlier_km` (filtro estatístico de Tukey/
  IQR) para descartar leituras espúrias — comuns em dados reais de
  abastecimento (erro de digitação, sensor com glitch, veículos "de apoio"
  sem hodômetro real que registram valores absurdos como 9.693.800 km).
- **`match_abastecimento_id` / `build_km_lookup` / `find_km_for_vehicle`**
  — cruzamento entre o "Número Ordem" do cadastro e o ID do relatório de
  abastecimento (formato `"<filial>/<numero>"`), tolerando zeros à
  esquerda.
- **`avaliar_status(...)`** — motor de regras que decide o status do
  veículo (veja a tabela abaixo).
- **`proxima_meta_apos_revisao(meta_atual, plano_km)`** — calcula a
  próxima meta de KM após a confirmação de uma revisão (ex.: 30.000 →
  60.000 → 90.000 km...).
- **`enrich_vehicles(veiculos, criterios_by_key)`** — combina a lista de
  veículos do banco com os critérios cadastrados e devolve cada veículo já
  com status, motivo, percentual de urgência etc. Usada por todas as
  páginas para evitar duplicar a lógica de avaliação.

### Regras de status

| Status | Condição |
|---|---|
| 🔵 **SEM CRITÉRIO** | Não há critério cadastrado para o tipo de chassi do veículo |
| 🟢 **OK** | Dentro de 90% do plano de KM e do tempo ativo máximo |
| 🟡 **ATENÇÃO** | Entre 90% e 100% do plano de KM ou do tempo ativo máximo |
| 🔴 **CRÍTICO** | Ultrapassou 100% do plano de KM (revisão vencida) |
| ⚪ **DESATIVADO POR TEMPO** | Idade do veículo > tempo ativo máximo cadastrado |
| ⚪ **DESATIVADO POR KM** | KM atual > limite absoluto de desativação (campo opcional do critério) |
| ⚪ **DESATIVADO MANUALMENTE** | Operador desativou manualmente na página "Veículos" |

A idade do veículo é calculada a partir do ano do chassi (1º de janeiro
daquele ano) até a data atual, pois a fonte de dados não traz mês/dia
exatos de fabricação.

## 5. Testes

A lógica de negócio pode ser testada isoladamente (sem subir o
Streamlit):

```python
import fleet_core as fc

# normalização
assert fc.normalize_chassis("LO-916 EURO VI")[0] == fc.normalize_chassis("LO916")[0]

# parsers
veiculos = fc.parse_cadastro_csv("sample_data/cadastro_veiculos.csv")
leituras = fc.parse_abastecimento_csv("sample_data/abastecimento.csv")
```

As páginas Streamlit também podem ser testadas com o framework oficial de
testes (`streamlit.testing.v1.AppTest`), sem precisar de navegador.

## 6. Limitações conhecidas / pontos de atenção

- O relatório de abastecimento fornecido tem cerca de **98% de cobertura**
  de cruzamento com o cadastro (alguns IDs do relatório não constam no
  cadastro — provavelmente veículos já baixados/vendidos). Esses casos
  aparecem nos logs de importação e simplesmente não atualizam o KM de
  nenhum veículo.
- O filtro de outliers de KM é heurístico (baseado na distribuição das
  leituras do próprio veículo no período do relatório). Para relatórios
  muito curtos (poucas leituras) ou frotas com veículos que rodam muito
  mais que a média em um mês, revise os valores importados na página
  **Veículos**.
- Para trocar de SQLite para PostgreSQL, apenas o arquivo `db.py` precisa
  ser adaptado (a interface de funções usada pelas páginas permanece a
  mesma).
