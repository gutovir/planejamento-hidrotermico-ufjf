"""Painel das execuções comparadas no notebook 03 do caso 1dtoy."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import graficos as g


PDDE = "#0B7285"
COBRE = "#8B5E3C"
CHAVES = ["scenario_id", "stage_id", "node_id"]
AF = "Afluência (m³/s)"
FATOR = "Fator de desconto"
FONTES = {
    "UHE1": g.CORES["UHE Batalha"],
    "UTE1": g.CORES["ERB Candeias"],
    "UTE2": g.CORES["BBF Baliza"],
    "Déficit": g.CORES["Déficit"],
}


def moeda(valor, casas=2):
    return f"{valor:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def grafico(fig, titulo, unidade, *, eixo="Mês", ajustado=False):
    g.base(fig, titulo, unidade)
    fig.update_xaxes(title=eixo, type="linear" if eixo == "Iteração" else "category")
    if ajustado:
        fig.update_yaxes(rangemode="normal")
    st.plotly_chart(fig, width="stretch", config={"scrollZoom": True})


def exibir_tabela(df, titulo, chave, *, casas=3, formatos=None, dados_csv=None):
    st.subheader(titulo)
    estilo = df.style.format(precision=casas, thousands=".", decimal=",", na_rep="—")
    probabilidades = {coluna: "{:.6f}" for coluna in df.select_dtypes(include="number")
                      if coluna.lower().startswith(("probabilidade", "peso "))}
    formatos = probabilidades | (formatos or {})
    if formatos:
        estilo = estilo.format(formatos, subset=list(formatos), thousands=".", decimal=",", na_rep="—")
    st.dataframe(estilo, hide_index=True, width="stretch")
    bruto = df if dados_csv is None else dados_csv
    st.download_button(
        "Baixar CSV · " + titulo,
        bruto.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"{chave}.csv",
        mime="text/csv",
        key=chave,
    )


def convergencia(dados, otimo):
    pdde, cobre = dados.convergencia, dados.convergencia_cobre
    inferiores = [
        ("ZINF PDDE", pdde["Iteração"], pdde["ZINF"], PDDE),
        ("ZINF COBRE", cobre["iteration"], cobre["lower_bound"], COBRE),
    ]
    superiores = [
        ("ZSUP PDDE amostral", pdde["Iteração"], pdde["ZSUP"], g.CORES["Déficit"]),
        ("ZSUP COBRE amostral", cobre["iteration"], cobre["upper_bound"], "#78858E"),
    ]
    final_cobre = (
        "ZINF final COBRE", cobre["iteration"],
        pd.Series(cobre["lower_bound"].iloc[-1], index=cobre.index), "#E8590C",
    )
    for titulo, series, referencia in (
        ("Convergência geral", [*inferiores, *superiores, final_cobre], True),
        ("Convergência ZINF", inferiores, True),
        ("Evolução ZSUP", superiores, False),
    ):
        valores = np.concatenate([np.asarray(serie[2]) for serie in series] + ([np.array([otimo])] if referencia else []))
        divisor, unidade = g.escala(valores)
        fig = go.Figure()
        for nome, eixo, custos, cor in series:
            fig.add_scatter(x=eixo.tolist(), y=(custos / divisor).tolist(), name=nome,
                            mode="lines", line=dict(color=cor, width=2),
                            hovertemplate=f"%{{y:,.4f}} {unidade}")
        if referencia:
            fig.add_scatter(x=[int(pdde["Iteração"].min()), int(pdde["Iteração"].max())],
                            y=[otimo / divisor] * 2, name="Ótimo exato da árvore",
                            mode="lines", line=dict(color="#202124", dash="dash"),
                            hovertemplate=f"%{{y:,.4f}} {unidade}")
        grafico(fig, titulo, unidade, eixo="Iteração", ajustado=titulo == "Convergência ZINF")
    st.caption("Cada ZSUP usa um forward da iteração. O custo médio da política final vem de 100 trajetórias comuns.")


def operacao_cobre_pareada(dados, oficial):
    """Usa os detalhes oficiais apenas se correspondem à avaliação do 03."""
    if oficial is None:
        return None
    esperado = dados.custos_pareados_estagios
    recebido = oficial.operacao
    if len(esperado) != len(recebido):
        return None
    pares = esperado.merge(recebido, on=CHAVES, validate="one_to_one")
    if len(pares) != len(esperado):
        return None
    for campo, oficial_coluna, atol in (
        (AF, "incremental_inflow_m3s", 1e-9),
        (FATOR, "discount_factor", 1e-12),
        ("COBRE nominal (R$)", "immediate_cost", 1e-5),
    ):
        if not np.allclose(pares[campo], pares[oficial_coluna], rtol=0, atol=atol):
            return None
    if not np.allclose(pares["COBRE descontado (R$)"],
                       pares["immediate_cost"] * pares["discount_factor"], rtol=0, atol=1e-5):
        return None
    termicas = oficial.termicas.pivot(index=CHAVES, columns="thermal_id", values="generation_mw")
    termicas = termicas.rename(columns={ident: oficial.nomes_termicas[ident] for ident in termicas.columns})
    return recebido.merge(termicas.reset_index(), on=CHAVES, validate="one_to_one")


def recorte(df, cenario):
    return df if cenario is None else df.loc[df["scenario_id"].eq(cenario)]


def mensal(df, meses):
    df_mensal = df.groupby("stage_id", sort=True).mean(numeric_only=True)
    return df_mensal.rename(index=meses)


def atendimento(df, fontes, carga, titulo):
    fig = go.Figure()
    for nome, coluna in fontes.items():
        fig.add_bar(x=df.index.tolist(), y=df[coluna].tolist(), name=nome, marker_color=FONTES[nome])
    fig.add_scatter(x=df.index.tolist(), y=carga.tolist(), name="Carga", mode="lines",
                    line=dict(color=g.CORES["Carga"], dash="dash"))
    fig.update_layout(barmode="stack")
    grafico(fig, titulo, "MW médios")


def operacao(dados, oficial, meses):
    cenarios = sorted(dados.operacao_pdde["scenario_id"].unique())
    cenario = st.selectbox("Trajetória de avaliação", [None, *cenarios],
                           format_func=lambda c: "Média das trajetórias" if c is None else f"Cenário {c}",
                           key="pdde03_operacao_cenario")
    pdde_t = recorte(dados.operacao_pdde, cenario)
    pdde = mensal(pdde_t, meses)
    cobre_t = operacao_cobre_pareada(dados, oficial)
    if cobre_t is not None:
        cobre_t = recorte(cobre_t, cenario)
        cobre = mensal(cobre_t, meses)
        carga = cobre["load_mw"]
    else:
        cobre = None
        carga = pdde[["UHE1 (MW)", "UTE1 (MW)", "UTE2 (MW)", "Déficit (MW)"]].sum(axis=1) - pdde["Excesso (MW)"]

    atendimento(pdde, {nome: f"{nome} (MW)" for nome in FONTES}, carga, "Atendimento à carga · PDDE")
    if cobre is not None:
        ute1, ute2 = (oficial.nomes_termicas[ident] for ident in sorted(oficial.nomes_termicas))
        atendimento(cobre, {"UHE1": "generation_mw", "UTE1": ute1, "UTE2": ute2,
                            "Déficit": "deficit_mw"}, carga, "Atendimento à carga · COBRE")
    elif oficial is not None:
        st.caption("O ZIP oficial disponível tem registros diferentes da comparação pareada. Use o ZIP da mesma execução para ver o despacho COBRE lado a lado.")

    for titulo, unidade, coluna_pdde, coluna_cobre, inicial in (
        ("Volume armazenado", "hm³", "Volume final (hm³)", "storage_final_hm3", True),
        ("Turbinamento", "m³/s", "Turbinado (m³/s)", "turbined_m3s", False),
        ("Déficit", "MW médios", "Déficit (MW)", "deficit_mw", False),
    ):
        fig = go.Figure()
        series = [("PDDE", pdde[coluna_pdde], PDDE, pdde["Volume inicial (hm³)"].iloc[0])]
        if cobre is not None:
            series.append(("COBRE", cobre[coluna_cobre], COBRE, cobre["storage_initial_hm3"].iloc[0]))
        for nome, dados_serie, cor, primeiro in series:
            if inicial:
                fig.add_scatter(x=["Inicial", *dados_serie.index], y=[primeiro, *dados_serie], name=nome,
                                mode="lines+markers", line=dict(color=cor))
            else:
                fig.add_bar(x=dados_serie.index.tolist(), y=dados_serie.mask(dados_serie.abs() < 1e-7, 0).tolist(),
                            name=nome, marker_color=cor)
        grafico(fig, titulo, unidade)
    exibir_tabela(pdde_t, "Operação PDDE por estágio", "pdde03_operacao_filtrada")


def custos(dados, meses):
    pares = dados.custos_pareados_estagios
    totais = dados.custos_pareados_trajetorias
    mensais = mensal(pares, meses)
    for tipo, titulo in (("nominal", "Custo imediato mensal nominal"),
                         ("descontado", "Custo imediato mensal descontado")):
        colunas = [f"{nome} {tipo} (R$)" for nome in ("PDDE", "COBRE")]
        divisor, unidade = g.escala(mensais[colunas].to_numpy())
        fig = go.Figure()
        for nome, coluna, cor in zip(("PDDE", "COBRE"), colunas, (PDDE, COBRE)):
            fig.add_bar(x=mensais.index.tolist(), y=(mensais[coluna] / divisor).tolist(), name=nome,
                        marker_color=cor, hovertemplate=f"%{{y:,.4f}} {unidade}")
        grafico(fig, titulo, unidade)

    colunas = ["PDDE descontado (R$)", "COBRE descontado (R$)"]
    valores = totais[colunas].to_numpy()
    divisor, unidade = g.escala(valores)
    limite = np.histogram_bin_edges(valores.ravel() / divisor, bins=20)
    meio = (limite[1:] + limite[:-1]) / 2
    fig = go.Figure()
    for nome, coluna, cor in zip(("PDDE", "COBRE"), colunas, (PDDE, COBRE)):
        contagem, _ = np.histogram(totais[coluna] / divisor, bins=limite)
        fig.add_bar(x=meio.tolist(), y=contagem.tolist(), width=(np.diff(limite) * 0.95).tolist(),
                    name=nome, marker_color=cor, opacity=0.65)
    fig.update_layout(barmode="overlay")
    g.base(fig, "Distribuição do custo total descontado", "Trajetórias")
    fig.update_xaxes(title=unidade, type="linear")
    st.plotly_chart(fig, width="stretch", config={"scrollZoom": True})

    exibir_tabela(totais, "Custos pareados por trajetória", "pdde03_custos_pareados_trajetorias", casas=6)
    ids = sorted(pares["scenario_id"].unique())
    cenario = st.selectbox("Cenário para detalhar os custos por estágio", ids, key="pdde03_custos_cenario")
    detalhe = recorte(pares, cenario).assign(Mês=lambda df: df["stage_id"].map(meses))
    exibir_tabela(detalhe, "Custos pareados por estágio", "pdde03_custos_pareados_estagios", casas=6)


def validar(dados):
    df = dados.consolidado
    exibicao = df.set_index("Indicador").T.reset_index(names="Indicador")
    for coluna in exibicao.columns[1:]:
        exibicao[coluna] = exibicao[coluna].map(
            lambda x: moeda(x, 6) if isinstance(x, (int, float, np.number)) and pd.notna(x) else x
        )
    exibir_tabela(exibicao, "Indicadores consolidados", "pdde03_consolidado", dados_csv=df)
    exibir_tabela(dados.estatistica_pareada, "Diferenças pareadas · IC95%", "pdde03_estatistica_pareada", casas=6)
    exibir_tabela(dados.cmo, "Custo marginal de operação · R$/MWh", "pdde03_cmo", casas=4)
    auditoria = dados.validacao_operativa
    falhas = auditoria["Resíduo máximo"].gt(auditoria["Tolerância"])
    if falhas.any():
        st.warning(f"{falhas.sum()} verificações estão acima da tolerância indicada no arquivo.")
    else:
        st.success(f"As {len(auditoria)} verificações de balanço, limites e custos passaram nas tolerâncias do notebook.")
    exibir_tabela(auditoria, "Auditoria operativa", "pdde03_validacao_operativa",
                 formatos={"Resíduo máximo": "{:.2e}", "Tolerância": "{:.2e}"})


def render_validacao_pdde(dados, *, oficial=None, zip_resultados=None):
    meses = dados.operacao_pdde.drop_duplicates("stage_id").set_index("stage_id")["Mês"].to_dict()
    resumo = dados.consolidado.set_index("Indicador")
    otimo = resumo.loc["Ótimo exato da árvore", "Ótimo exato (R$)"]
    colunas = st.columns(4)
    colunas[0].metric("Ótimo da árvore", "R$ " + moeda(otimo))
    for coluna, nome in zip(colunas[1:3], ("ZINF PDDE", "ZINF COBRE")):
        linha = resumo.loc[nome]
        coluna.metric(nome, "R$ " + moeda(linha["ZINF final (R$)"]),
                      help=f"Gap de R$ {moeda(linha['Gap absoluto (R$)'])} para o ótimo.")
    colunas[3].metric("Trajetórias pareadas", len(dados.custos_pareados_trajetorias))
    st.caption(f"Fonte da avaliação: {resumo.loc['ZINF COBRE', 'Fonte da avaliação']}. A execução exibida veio do notebook 03.")

    fcf = getattr(dados, "fcf", None)
    nomes = ["Convergência", "Operação", "Custos e trajetórias", "Validação"]
    if fcf is not None and not fcf.empty:
        nomes.insert(1, "Função de custo futuro")
    abas = dict(zip(nomes, st.tabs(nomes)))
    with abas["Convergência"]:
        convergencia(dados, otimo)
        with st.expander("Históricos por iteração"):
            exibir_tabela(dados.convergencia, "Histórico PDDE", "pdde03_convergencia")
            exibir_tabela(dados.convergencia_cobre, "Histórico COBRE", "pdde03_convergencia_cobre")
    if "Função de custo futuro" in abas:
        with abas["Função de custo futuro"]:
            mes = st.selectbox("Estágio de referência", fcf["Mês"].unique().tolist())
            curva = fcf.loc[fcf["Mês"].eq(mes)].sort_values("Volume final (hm³)")
            divisor, unidade = g.escala(curva["Custo futuro (R$)"])
            fig = go.Figure(go.Scatter(x=curva["Volume final (hm³)"].tolist(),
                                      y=(curva["Custo futuro (R$)"] / divisor).tolist(),
                                      line=dict(color=COBRE), name="FCF final", mode="lines"))
            g.base(fig, f"FCF usada após {mes}", unidade)
            fig.update_xaxes(title="Volume final (hm³)", type="linear")
            st.plotly_chart(fig, width="stretch", config={"scrollZoom": True})
            exibir_tabela(curva, "Custos futuros amostrados", "pdde03_fcf")
    with abas["Operação"]:
        operacao(dados, oficial, meses)
    with abas["Custos e trajetórias"]:
        custos(dados, meses)
    with abas["Validação"]:
        validar(dados)
    if zip_resultados is not None:
        st.download_button("Baixar resultados PDDE 03 (.zip)", zip_resultados,
                           "Resultados_PDDE_03.zip", "application/zip")
