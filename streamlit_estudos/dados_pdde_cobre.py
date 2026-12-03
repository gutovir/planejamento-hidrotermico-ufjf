"""Leitura dos resultados produzidos pelos notebooks 03 e 04."""

from dataclasses import dataclass
from io import BytesIO
import json
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import numpy as np
import pandas as pd


PASTA_ESTUDO = Path(__file__).resolve().parent.parent / "Materiais de estudo" / "9 - Cobre"
PASTA_VALIDACAO = PASTA_ESTUDO / "Resultados_PDDE_03"
ZIP_COBRE_OFICIAL = PASTA_ESTUDO / "Resultados_COBRE_04" / "cobre-1dtoy.zip"
NOTEBOOK_VALIDACAO = PASTA_ESTUDO / "03_PDDE_Validacao_COBRE_1dtoy.ipynb"
PASTA_PUBLICADA = Path(__file__).resolve().parent / "dados_1dtoy"
CHAVES_ESTAGIO = ["scenario_id", "stage_id", "node_id"]
COLUNAS_FCF = ["Mês", "Volume final (hm³)", "Custo futuro (R$)"]
CUSTOS_PAREADOS = [
    "PDDE nominal (R$)", "COBRE nominal (R$)", "PDDE descontado (R$)", "COBRE descontado (R$)",
]
COLUNAS_VALIDACAO = {
    "cmo": ["Mês", "CMO PDDE (R$/MWh)", "CMO COBRE (R$/MWh)", "Diferença (R$/MWh)"],
    "consolidado": [
        "Indicador", "Ótimo exato (R$)", "ZINF final (R$)", "Gap absoluto (R$)", "Gap (%)",
        "Custo médio nominal (R$)", "Custo esperado em valor presente (R$)", "CMO médio (R$/MWh)",
        "Tempo treino / PL exato (s)", "Tempo avaliação (s)", "Solucionador", "Fonte da avaliação",
    ],
    "convergencia": ["Iteração", "ZINF", "ZSUP"],
    "convergencia_cobre": ["iteration", "lower_bound", "upper_bound"],
    "custos_pareados_estagios": [
        *CHAVES_ESTAGIO, "Afluência (m³/s)", "Fator de desconto", *CUSTOS_PAREADOS,
    ],
    "custos_pareados_trajetorias": [
        "scenario_id", *CUSTOS_PAREADOS, "Diferença nominal (R$)", "Diferença descontado (R$)",
    ],
    "estatistica_pareada": [
        "Base", "Pares", "Diferença média (R$)", "IC95% inferior (R$)", "IC95% superior (R$)",
    ],
    "operacao_pdde": [
        "scenario_id", "stage_id", "Mês", "Afluência (m³/s)", "Volume inicial (hm³)", "Volume final (hm³)",
        "Turbinado (m³/s)", "Vertido (m³/s)", "UHE1 (MW)", "UTE1 (MW)", "UTE2 (MW)", "Déficit (MW)",
        "Excesso (MW)", "Fator de desconto", "Custo imediato (R$)", "Custo descontado (R$)",
        "CMO (R$/MWh)",
    ],
    "validacao_operativa": ["Método", "Verificação", "Resíduo máximo", "Tolerância"],
}


@dataclass
class DadosValidacaoPDDE:
    cmo: pd.DataFrame
    consolidado: pd.DataFrame
    convergencia: pd.DataFrame
    convergencia_cobre: pd.DataFrame
    custos_pareados_estagios: pd.DataFrame
    custos_pareados_trajetorias: pd.DataFrame
    estatistica_pareada: pd.DataFrame
    operacao_pdde: pd.DataFrame
    validacao_operativa: pd.DataFrame
    fcf: pd.DataFrame | None = None


@dataclass
class DadosCobre:
    convergencia: pd.DataFrame
    operacao: pd.DataFrame
    termicas: pd.DataFrame
    aberturas: pd.DataFrame
    custos_trajetorias: pd.DataFrame
    horas_estagios: pd.Series
    nomes_termicas: dict[int, str]
    metadados: dict
    treino: dict
    simulacao: dict


def _conferir_tabela(dados, colunas, nome):
    ausentes = set(colunas).difference(dados.columns)
    if ausentes:
        raise ValueError(f"{nome} tem colunas ausentes: {', '.join(sorted(ausentes))}.")
    if dados.empty:
        raise ValueError(f"A tabela {nome} está vazia.")
    return dados


def _nome_csv_validacao(chave):
    return f"pdde03_{chave}.csv"


def zip_cobre_local():
    """Usa a execução local do notebook 04 ou a cópia publicada."""
    caminho = ZIP_COBRE_OFICIAL if ZIP_COBRE_OFICIAL.is_file() else PASTA_PUBLICADA / "cobre-1dtoy.zip"
    return caminho.read_bytes()


def _fcf_salva_local(convergencia):
    """Lê os pontos que o notebook 03 efetivamente plotou."""
    if not NOTEBOOK_VALIDACAO.is_file():
        return None
    notebook = json.loads(NOTEBOOK_VALIDACAO.read_text(encoding="utf-8"))
    marcador = "for (const opcoes of "
    prefixo = "FCF usada após "
    for celula in notebook["cells"]:
        for saida in celula.get("outputs", []):
            js = "".join(saida.get("data", {}).get("application/javascript", ""))
            posicao = js.find(marcador)
            if posicao == -1:
                continue
            try:
                graficos, _ = json.JSONDecoder().raw_decode(js[posicao + len(marcador):].lstrip())
            except json.JSONDecodeError:
                continue
            zinf = next((s["data"] for g in graficos for s in g.get("series", [])
                         if s["name"] == "ZINF PDDE"), None)
            if zinf is None or len(zinf) != len(convergencia):
                continue
            iteracoes, valores = zip(*zinf)
            if not np.array_equal(np.asarray(iteracoes, dtype=int), convergencia["Iteração"]):
                continue
            if not np.allclose(np.asarray(valores) * 1e6, convergencia.ZINF, rtol=0, atol=0.01):
                continue
            linhas = []
            for grafico in graficos:
                titulo = grafico["title"][0]["text"]
                if not titulo.startswith(prefixo) or grafico["yAxis"][0]["name"] != "R$ milhões":
                    continue
                mes = titulo.removeprefix(prefixo)
                for serie in grafico["series"]:
                    if serie["name"] == "FCF final":
                        linhas.extend((mes, float(v), custo * 1e6) for v, custo in serie["data"])
            if linhas:
                return pd.DataFrame(linhas, columns=COLUNAS_FCF)
    return None


def zip_validacao_local():
    """Usa os CSVs e a FCF do notebook 03 ou a cópia publicada."""
    nomes = [_nome_csv_validacao(chave) for chave in COLUNAS_VALIDACAO]
    if not all((PASTA_VALIDACAO / nome).is_file() for nome in nomes):
        return (PASTA_PUBLICADA / "Resultados_PDDE_03.zip").read_bytes()
    memoria = BytesIO()
    with ZipFile(memoria, "w", compression=ZIP_DEFLATED) as pacote:
        for nome in nomes:
            pacote.write(PASTA_VALIDACAO / nome, arcname=nome)
        convergencia = pd.read_csv(PASTA_VALIDACAO / _nome_csv_validacao("convergencia"))
        fcf = _fcf_salva_local(convergencia)
        if fcf is not None:
            pacote.writestr(_nome_csv_validacao("fcf"), fcf.to_csv(index=False))
    return memoria.getvalue()


def _abrir_zip(arquivo):
    entrada = BytesIO(arquivo) if isinstance(arquivo, bytes) else arquivo
    try:
        pacote = ZipFile(entrada)
    except BadZipFile as erro:
        raise ValueError("O arquivo enviado precisa ser um ZIP válido.") from erro
    if sum(item.file_size for item in pacote.infolist()) > 250 * 1024**2:
        pacote.close()
        raise ValueError("O conteúdo descompactado do ZIP ultrapassa 250 MB.")
    return pacote


def _membro(pacote, nome, *, opcional=False):
    candidatos = [
        item for item in pacote.infolist() if not item.is_dir()
        and (item.filename == nome or item.filename.endswith("/" + nome))
    ]
    if opcional and not candidatos:
        return None
    if len(candidatos) != 1:
        raise ValueError(f"O ZIP deve conter um único arquivo {nome}. Encontrados: {len(candidatos)}.")
    try:
        return pacote.read(candidatos[0])
    except (BadZipFile, RuntimeError) as erro:
        raise ValueError(f"Não foi possível ler {nome} no ZIP.") from erro


def carregar_validacao_pdde(arquivo=None):
    """Lê os nove CSVs locais ou o ZIP correspondente enviado pelo usuário."""
    arquivo = zip_validacao_local() if arquivo is None else arquivo
    with _abrir_zip(arquivo) as pacote:
        tabelas = {}
        for chave, colunas in COLUNAS_VALIDACAO.items():
            nome = _nome_csv_validacao(chave)
            dados = pd.read_csv(BytesIO(_membro(pacote, nome)))
            tabelas[chave] = _conferir_tabela(dados, colunas, nome)
        conteudo_fcf = _membro(pacote, _nome_csv_validacao("fcf"), opcional=True)
        fcf = None if conteudo_fcf is None else _conferir_tabela(
            pd.read_csv(BytesIO(conteudo_fcf)), COLUNAS_FCF, _nome_csv_validacao("fcf")
        )
    indicadores = tabelas["consolidado"]["Indicador"]
    esperados = {"Ótimo exato da árvore", "ZINF PDDE", "ZINF COBRE"}
    if not esperados.issubset(indicadores) or indicadores.duplicated().any():
        raise ValueError("A tabela consolidada precisa identificar o ótimo, o ZINF da PDDE e o ZINF do COBRE.")
    for chave, campos in (
        ("operacao_pdde", ["scenario_id", "stage_id"]),
        ("custos_pareados_estagios", ["scenario_id", "stage_id"]),
        ("custos_pareados_trajetorias", ["scenario_id"]),
    ):
        if tabelas[chave].duplicated(campos).any():
            raise ValueError(f"A tabela {chave} contém registros duplicados por cenário ou estágio.")
    return DadosValidacaoPDDE(**tabelas, fcf=fcf)


def _ler_parquet(pacote, nome, colunas):
    return _conferir_tabela(pd.read_parquet(BytesIO(_membro(pacote, nome))), colunas, nome)


def _metadados_json(pacote, nome):
    dados = json.loads(_membro(pacote, nome))
    if not isinstance(dados, dict):
        raise ValueError(f"Metadados inválidos em {nome}.")
    return dados


def _ler_horas_estagios(pacote, operacao):
    prefixo = "output/simulation/buses/"
    particoes = [
        item for item in pacote.infolist() if not item.is_dir()
        and f"{prefixo}scenario_id=" in item.filename and item.filename.endswith("/data.parquet")
    ]
    if not particoes:
        raise ValueError("O ZIP oficial não contém as partições de operação das barras.")
    colunas = [*CHAVES_ESTAGIO, "load_mw", "load_mwh"]
    barras = pd.concat([
        pd.read_parquet(BytesIO(pacote.read(item)), columns=colunas) for item in particoes
    ], ignore_index=True)
    if barras.duplicated(CHAVES_ESTAGIO).any() or not barras.load_mw.gt(0).all():
        raise ValueError("O 1dtoy exige um registro de carga positiva por cenário e estágio.")
    cargas = barras.set_index(CHAVES_ESTAGIO).sort_index()
    operacao = operacao.set_index(CHAVES_ESTAGIO).sort_index()
    if not cargas.index.equals(operacao.index) or not np.allclose(cargas.load_mw, operacao.load_mw):
        raise ValueError("Os registros de carga do ZIP oficial não correspondem às trajetórias.")
    horas = cargas.load_mwh.div(cargas.load_mw).groupby("stage_id").agg(["min", "max"])
    if not np.isfinite(horas).all().all() or not horas["min"].gt(0).all():
        raise ValueError("As durações oficiais dos estágios devem ser positivas.")
    if not np.allclose(horas["min"], horas["max"], rtol=0, atol=1e-8):
        raise ValueError("Há durações de estágio divergentes entre os cenários oficiais.")
    return horas["min"].rename("horas")


def _ler_nomes_termicas(pacote, termicas):
    entidades = pd.read_csv(BytesIO(_membro(pacote, "output/training/dictionaries/entities.csv")))
    codigos = _metadados_json(pacote, "output/training/dictionaries/codes.json")["entity_type"]
    geradores = entidades.loc[entidades.entity_type_code.astype(str).map(codigos).eq("thermal")]
    nomes = geradores.set_index("entity_id")["name"].to_dict()
    if set(nomes) != set(termicas.thermal_id):
        raise ValueError("Os identificadores térmicos não correspondem ao cadastro oficial.")
    return nomes


def _custos_cenarios(operacao, resumo):
    custos = operacao.groupby("scenario_id").agg(
        custo_nominal_brl=("immediate_cost", "sum"),
        custo_descontado_brl=("custo_descontado_brl", "sum"),
        evaluation_weight=("evaluation_weight", "first"),
    )
    resumo = resumo.set_index("scenario_id").sort_index()
    if resumo.index.has_duplicates or not custos.index.equals(resumo.index):
        raise ValueError("O resumo oficial não corresponde aos cenários avaliados.")
    if not np.allclose(custos.custo_descontado_brl, resumo.discounted_immediate_cost, rtol=0, atol=1e-6):
        raise ValueError("As somas dos custos descontados divergem do resumo oficial dos cenários.")
    custos["probability"] = resumo.probability
    return custos.reset_index()


def carregar_cobre_oficial(arquivo=None):
    """Lê o ZIP do notebook 04 sem extrair arquivos ou reexecutar o Novo Modelo."""
    arquivo = zip_cobre_local() if arquivo is None else arquivo
    with _abrir_zip(arquivo) as pacote:
        metadados = _metadados_json(pacote, "comparacao/metadados_execucao.json")
        treino = _metadados_json(pacote, "output/training/metadata.json")
        simulacao = _metadados_json(pacote, "output/simulation/metadata.json")
        convergencia = _ler_parquet(pacote, "output/training/convergence.parquet", [
            "iteration", "lower_bound", "upper_bound",
        ])
        operacao = _ler_parquet(pacote, "comparacao/trajetorias.parquet", [
            *CHAVES_ESTAGIO, "load_mw", "immediate_cost", "discount_factor", "spot_price",
            "incremental_inflow_m3s", "storage_initial_hm3", "storage_final_hm3", "generation_mw",
            "turbined_m3s", "spillage_m3s", "deficit_mw", "deficit_mwh", "excess_mw",
            "custo_descontado_brl", "opening_index", "conditional_probability", "evaluation_weight",
            "tree_path_probability",
        ])
        termicas = _ler_parquet(pacote, "comparacao/geracao_termica.parquet", [
            *CHAVES_ESTAGIO, "thermal_id", "generation_mw",
        ])
        aberturas = _ler_parquet(pacote, "comparacao/aberturas.parquet", [
            "stage_id", "opening_index", "incremental_inflow_m3s", "conditional_probability",
        ])
        resumo = _ler_parquet(pacote, "output/simulation/scenario_summary.parquet", [
            "scenario_id", "discounted_immediate_cost", "probability",
        ])
        horas_estagios = _ler_horas_estagios(pacote, operacao)
        nomes_termicas = _ler_nomes_termicas(pacote, termicas)
    custos_trajetorias = _custos_cenarios(operacao, resumo)
    return DadosCobre(
        convergencia=convergencia, operacao=operacao, termicas=termicas,
        aberturas=aberturas, custos_trajetorias=custos_trajetorias, horas_estagios=horas_estagios,
        nomes_termicas=nomes_termicas, metadados=metadados, treino=treino, simulacao=simulacao,
    )
