"""Painel da execução oficial do caso 1dtoy no Novo Modelo."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import graficos as g


COR_HIDRO = g.CORES["UHE Batalha"]
CORES_TERMICAS = (g.CORES["ERB Candeias"], g.CORES["BBF Baliza"])
COLUNAS_OPERACAO = {
    "load_mw": "Carga (MW médios)",
    "spot_price": "CMO (R$/MWh)",
    "deficit_mwh": "Déficit (MWh)",
    "storage_initial_hm3": "Volume inicial (hm³)",
    "storage_final_hm3": "Volume final (hm³)",
    "generation_mw": "Geração hidrelétrica (MW médios)",
    "turbined_m3s": "Turbinamento (m³/s)",
    "immediate_cost": "Custo imediato nominal (R$)",
}
COLUNAS_IDENTIFICACAO = {
    "scenario_id": "Cenário",
    "stage_id": "ID do estágio",
    "node_id": "Nó",
    "opening_index": "ID da abertura",
    "incremental_inflow_m3s": "Afluência incremental (m³/s)",
    "conditional_probability": "Probabilidade condicional",
    "evaluation_weight": "Peso na avaliação",
    "tree_path_probability": "Probabilidade do caminho na árvore",
}
COLUNAS_CUSTOS_TRAJETORIAS = {
    "custo_nominal_brl": "Custo total nominal (R$)",
    "custo_descontado_brl": "Custo total descontado (R$)",
    "probability": "Probabilidade registrada pelo solver",
}
COLUNAS_OPERACAO_DETALHADA = {
    **COLUNAS_IDENTIFICACAO,
    **COLUNAS_OPERACAO,
    "discount_factor": "Fator de desconto",
    "deficit_mw": "Déficit (MW médios)",
    "excess_mw": "Excesso (MW médios)",
    "spillage_m3s": "Vertimento (m³/s)",
    "probability": "Probabilidade registrada pelo solver",
    "custo_descontado_brl": "Custo imediato em valor presente (R$)",
}


def _nome_estagio(valor):
    return f"Estágio {valor + 1}"


def _media_estagio(dados, colunas):
    pesos = dados["evaluation_weight"]
    grupos = dados["stage_id"]
    soma = dados[colunas].mul(pesos, axis=0).groupby(grupos).sum()
    return soma.div(pesos.groupby(grupos).sum(), axis=0)


def _grafico(titulo, eixo_x, x, series, unidade, *, barras=False, moeda=False, ajustar_y=False):
    figura = go.Figure()
    divisor, rotulo = 1.0, unidade
    if moeda:
        divisor, rotulo = g.escala(np.concatenate([np.asarray(valores) for _, valores, _ in series]))
    for nome, valores, cor in series:
        if moeda:
            numeros = np.asarray(valores, dtype=float)
            texto = [f"R$ {g.moeda(v)}" for v in numeros]
        else:
            numeros = np.asarray(valores, dtype=float)
            numeros = np.where(np.abs(numeros) < 1e-7, 0.0, numeros)
            texto = [f"{v:,.4f} {unidade}".translate(str.maketrans(',.', '.,')) for v in numeros]
        opcoes = dict(
            x=x, y=numeros / divisor, name=nome, customdata=texto,
            hovertemplate="%{customdata}<extra>%{fullData.name}</extra>",
        )
        if barras:
            figura.add_bar(**opcoes, marker_color=cor)
        else:
            figura.add_scatter(**opcoes, mode="lines+markers", line_color=cor, marker_size=5)
    g.base(figura, titulo, rotulo)
    figura.update_xaxes(title=eixo_x)
    if eixo_x == "Iteração":
        figura.update_xaxes(type="linear", tickformat="d")
    if ajustar_y:
        figura.update_yaxes(rangemode="normal")
    st.plotly_chart(figura, width="stretch", config={"scrollZoom": True, "displaylogo": False})


def _tabela_padrao(df, titulo, chave):
    st.subheader(titulo)
    st.dataframe(df, hide_index=True, width="stretch")
    st.download_button(
        f"Baixar CSV · {titulo}", df.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"{chave}.csv", mime="text/csv", key=chave,
    )


def _mostrar_convergencia(historico):
    iteracoes = historico["iteration"]
    zinf = ("ZINF COBRE", historico["lower_bound"], g.CORES["Custo"])
    zsup = ("ZSUP amostral COBRE", historico["upper_bound"], g.CORES["Déficit"])
    st.caption(
        "Com um forward por iteração, cada ZSUP é o custo de uma trajetória amostrada. "
        "O custo médio da política final vem das trajetórias de avaliação."
    )
    _grafico("Convergência do Novo Modelo", "Iteração", iteracoes, [zinf, zsup], "R$", moeda=True)
    col_zinf, col_zsup = st.columns(2)
    with col_zinf:
        _grafico("ZINF do Novo Modelo", "Iteração", iteracoes, [zinf], "R$", moeda=True, ajustar_y=True)
    with col_zsup:
        _grafico("ZSUP amostral do Novo Modelo", "Iteração", iteracoes, [zsup], "R$", moeda=True)


def _mostrar_operacao(dados, mensal):
    estagios = [_nome_estagio(t) for t in mensal.index]
    termicas = dados.termicas.merge(
        dados.operacao[["scenario_id", "stage_id", "node_id", "evaluation_weight"]],
        on=["scenario_id", "stage_id", "node_id"], validate="many_to_one",
    )
    geracao_termica = [
        (dados.nomes_termicas[identificador], _media_estagio(ute, ["generation_mw"])["generation_mw"].reindex(mensal.index),
         CORES_TERMICAS[i % len(CORES_TERMICAS)])
        for i, (identificador, ute) in enumerate(termicas.groupby("thermal_id"))
    ]
    st.caption(f"Médias por estágio nas {len(dados.custos_trajetorias)} trajetórias oficiais de avaliação.")
    col_volume, col_turbinado = st.columns(2)
    with col_volume:
        _grafico(
            "Volume armazenado médio", "Estágio", ["Inicial", *estagios],
            [("UHE1", [mensal["storage_initial_hm3"].iloc[0], *mensal["storage_final_hm3"]], COR_HIDRO)], "hm³",
        )
    with col_turbinado:
        _grafico(
            "Turbinamento médio", "Estágio", estagios, [("UHE1", mensal["turbined_m3s"], COR_HIDRO)],
            "m³/s", barras=True,
        )
    col_hidro, col_termicas = st.columns(2)
    with col_hidro:
        _grafico(
            "Geração hidrelétrica média", "Estágio", estagios, [("UHE1", mensal["generation_mw"], COR_HIDRO)],
            "MW médios", barras=True,
        )
    with col_termicas:
        _grafico("Geração térmica média por usina", "Estágio", estagios, geracao_termica, "MW médios", barras=True)
    col_deficit, col_cmo = st.columns(2)
    with col_deficit:
        _grafico(
            "Déficit energético médio", "Estágio", estagios,
            [("Energia não atendida", mensal["deficit_mwh"], g.CORES["Déficit"])], "MWh", barras=True,
        )
    with col_cmo:
        _grafico(
            "Custo marginal de operação", "Estágio", estagios, [("CMO médio", mensal["spot_price"], COR_HIDRO)],
            "R$/MWh",
        )
    _grafico(
        "Custo imediato médio mensal", "Estágio", estagios,
        [("COBRE nominal", mensal["immediate_cost"], "#B89A82")], "R$", barras=True, moeda=True,
    )


def _mostrar_execucao(dados, tabela):
    meta = dados.metadados
    treino = meta["treinamento"]
    valores = {
        "Novo Modelo": meta["versao_novo_modelo"],
        "HiGHS": meta["versao_highs"],
        "Iterações": treino["iteracoes"],
        "Aberturas por estágio": ", ".join(map(str, treino["aberturas_por_estagio"])),
        "Forwards por iteração": treino["forwards"],
        "Desconto anual": f'{treino["desconto_anual"]:.0%}',
        "Trajetórias avaliadas": treino["trajetorias_avaliadas"],
        "Semente do deck": meta["sementes"]["cenarios_deck"],
        "Tempo de treinamento (s)": meta["tempos_s"]["treinamento"],
        "Tempo de simulação (s)": meta["tempos_s"]["simulacao"],
        "Tempo total da execução oficial (s)": meta["tempos_s"]["execucao_oficial_total"],
    }
    execucao = pd.DataFrame(valores.items(), columns=["Indicador", "Valor"])
    # A coluna Valor combina versões, tempos e contagens.
    execucao["Valor"] = execucao["Valor"].map(lambda v: f"{v:.3f}".replace(".", ",") if isinstance(v, float) else str(v))
    tabela(execucao, "Parâmetros da execução", "cobre04_execucao")
    with st.expander("Ambiente, sementes e proveniência"):
        st.json(meta, expanded=False)


def render_cobre_oficial(dados, *, tabela=None, zip_resultados=None):
    """Apresenta as saídas oficiais já executadas e os respectivos arquivos."""
    tabela = _tabela_padrao if tabela is None else tabela
    historico = dados.convergencia.sort_values("iteration")
    mensal = _media_estagio(dados.operacao, list(COLUNAS_OPERACAO))
    horas = dados.horas_estagios.reindex(mensal.index)
    cmo_medio = float(np.average(mensal["spot_price"], weights=horas))
    trajetorias = dados.custos_trajetorias
    custo_medio = float(trajetorias["custo_descontado_brl"] @ trajetorias["evaluation_weight"])

    kpis = st.columns(4)
    for coluna, rotulo, valor in (
        (kpis[0], "ZINF final", historico["lower_bound"].iloc[-1]),
        (kpis[1], "Custo médio descontado", custo_medio),
    ):
        divisor, unidade = g.escala([valor])
        coluna.metric(f"{rotulo} ({unidade})", g.moeda(valor / divisor), help=f"R$ {g.moeda(valor)}")
    kpis[2].metric("CMO médio (R$/MWh)", g.moeda(cmo_medio), help="Média por estágio ponderada pelas horas.")
    kpis[3].metric("Trajetórias avaliadas", len(trajetorias))
    st.caption(f'Novo Modelo {dados.metadados["versao_novo_modelo"]} · HiGHS {dados.metadados["versao_highs"]}')
    if zip_resultados is not None:
        st.download_button(
            "Baixar resultados oficiais (.zip)", zip_resultados, file_name="cobre-1dtoy.zip",
            mime="application/zip", key="cobre04_download_zip",
        )

    convergencia, operacao, tabelas, execucao = st.tabs(["Convergência", "Operação", "Tabelas", "Execução"])
    with convergencia:
        _mostrar_convergencia(historico)
    with operacao:
        _mostrar_operacao(dados, mensal)
    with tabelas:
        mensal_exibido = mensal.rename(columns=COLUNAS_OPERACAO)
        mensal_exibido.insert(0, "Estágio", [_nome_estagio(t) for t in mensal.index])
        tabela(mensal_exibido, "Médias por estágio", "cobre04_medias")
        tabela(historico, "Histórico oficial de convergência", "cobre04_convergencia")
        tabela(dados.aberturas.rename(columns=COLUNAS_IDENTIFICACAO), "Aberturas e probabilidades", "cobre04_aberturas")
        tabela(
            trajetorias.rename(columns=COLUNAS_IDENTIFICACAO | COLUNAS_CUSTOS_TRAJETORIAS),
            "Custos por trajetória", "cobre04_custos_trajetorias",
        )
        tabela(
            dados.operacao.rename(columns=COLUNAS_OPERACAO_DETALHADA),
            "Operação por cenário e estágio", "cobre04_operacao",
        )
        tabela(
            dados.termicas.rename(columns=COLUNAS_IDENTIFICACAO | {
                "thermal_id": "ID da UTE", "generation_mw": "Geração térmica (MW médios)",
            }),
            "Geração térmica por cenário e estágio", "cobre04_termicas",
        )
    with execucao:
        _mostrar_execucao(dados, tabela)
