"""Laboratório do notebook 02 de PDDE da UHE Batalha."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import graficos as g
from dados import MESES
from modelo_pdde_batalha import (
    CENARIOS, ENGOLIMENTO, FATOR_VOLUME, HORAS, LIMITE_AVALIACAO_ARVORE,
    LIMITE_GAP_TREINAMENTO, POTENCIA_NOMINAL, PRODUTIVIDADE, UTEs, VMAX, VMIN,
    ParametrosPDDE, operacao_forward, simular_pdde,
)
from pagina_pdde import exibir_tabela


PREFIXO = "pdde_batalha_"
GRAFO = Path(__file__).with_name("grafo_pdde_batalha.html")


def _parametros(numero, seletor, restaurar):
    padrao = ParametrosPDDE()
    with st.sidebar:
        st.header("Parâmetros da PDDE")
        st.button("Restaurar este estudo", on_click=restaurar, args=(PREFIXO,), key=PREFIXO + "reset")
        with st.form(PREFIXO + "formulario", border=False):
            mes = seletor("Mês inicial", MESES, index=padrao.mes_inicial - 1, key=PREFIXO + "mes")
            estagios = numero("Estágios (meses)", min_value=1, max_value=12, value=padrao.estagios,
                              key=PREFIXO + "estagios")
            carga = numero("Carga (MW médios)", min_value=0.0, value=padrao.carga, key=PREFIXO + "carga")
            volume = numero("Volume inicial (hm³)", min_value=VMIN, max_value=VMAX, value=padrao.volume_inicial,
                            format="%.2f", key=PREFIXO + "vi")
            deficit = numero("Custo do déficit (R$/MWh)", min_value=0.0, value=padrao.custo_deficit,
                             key=PREFIXO + "cdef")
            with st.expander("Treinamento", expanded=True):
                aberturas = numero("Aberturas por mês", min_value=1, max_value=len(CENARIOS), value=padrao.aberturas,
                                  key=PREFIXO + "aberturas")
                forwards = numero("Forwards por iteração", min_value=1, value=padrao.forwards,
                                  key=PREFIXO + "forwards")
                semente = numero("Semente", min_value=0, value=padrao.semente, key=PREFIXO + "semente")
                iteracoes = numero("Máximo de iterações", min_value=1, value=padrao.iteracoes,
                                   key=PREFIXO + "iteracoes")
                tolerancia = numero("Tolerância do gap (R$)", min_value=0.0001, value=padrao.tolerancia,
                                    format="%.4f", key=PREFIXO + "tolerancia")
            simular = st.form_submit_button("Simular", type="primary", key=PREFIXO + "simular")
    return ParametrosPDDE(
        mes_inicial=MESES.index(mes) + 1, estagios=estagios, aberturas=aberturas, forwards=forwards,
        semente=semente, iteracoes=iteracoes, tolerancia=tolerancia, volume_inicial=volume,
        carga=carga, custo_deficit=deficit,
    ), simular


def _grafico(fig):
    st.plotly_chart(fig, width="stretch", config={"scrollZoom": True})


def _convergencia(resultado, p):
    hist = resultado.historico
    series = [
        ("ZINF", g.CORES["Custo"], "solid"),
        ("ZSUP amostral", g.CORES["Déficit"], "solid"),
    ]
    if "Custo da política" in hist:
        series.append(("Custo da política", "#8B5E3C", "dash"))
    otimo = resultado.otimo_exato
    valores = [*hist["Faixa inferior"], *hist["Faixa superior"]]
    for nome, _, _ in series:
        valores.extend(hist[nome])
    if otimo is not None:
        valores.append(otimo)
    divisor, unidade = g.escala(valores)
    x = hist["Iteração"].tolist()
    fig = go.Figure()
    if p.forwards > 1:
        fig.add_scatter(x=x, y=hist["Faixa inferior"] / divisor, mode="lines",
                        line=dict(width=0), showlegend=False, hoverinfo="skip")
        fig.add_scatter(x=x, y=hist["Faixa superior"] / divisor, mode="lines", fill="tonexty",
                        fillcolor="rgba(102,178,178,.22)", line=dict(width=0), name="Faixa dos forwards",
                        hoverinfo="skip")
    tooltip = f"%{{y:,.4f}} {unidade}"
    for nome, cor, traco in series:
        fig.add_scatter(x=x, y=hist[nome] / divisor, name=nome, mode="lines+markers",
                        line=dict(color=cor, dash=traco), hovertemplate=tooltip)
    if otimo is not None:
        fig.add_scatter(x=x, y=[otimo / divisor] * len(x), name="Ótimo exato da árvore",
                        mode="lines" if len(x) > 1 else "markers",
                        line=dict(color="#202124", dash="dash"), hovertemplate=tooltip)
    g.base(fig, "Convergência da PDDE", unidade)
    fig.update_xaxes(type="linear", title="Passagem forward", dtick=max(1, (len(x) + 19) // 20))
    _grafico(fig)
    st.caption("O ZSUP amostral é a média dos custos dos forwards. O gap verificado usa o custo da política na árvore.")
    if resultado.convergiu:
        st.success(f"Gap da árvore dentro da tolerância após {len(hist)} passagens forward.")
    else:
        st.info(f"Treinamento encerrado após {len(hist)} passagens forward.")
    exibir_tabela(hist.mask(hist.abs() < 1e-8, 0), "Histórico de convergência (R$)",
                  PREFIXO + "convergencia", dados_csv=hist)


def _aberturas(resultado):
    meses = resultado.sistema["Meses"]
    candidatos = resultado.candidatos * FATOR_VOLUME
    indices = resultado.indices_aberturas
    caminhos = np.take_along_axis(indices, resultado.caminhos, axis=1)
    dados = dict(meses=meses, cenarios=CENARIOS, candidatos=candidatos.tolist(),
                 aberturas=indices.tolist(), forwards=caminhos.T.tolist())
    html = GRAFO.read_text(encoding="utf-8").replace("__DADOS_DO_GRAFO__", json.dumps(dados, ensure_ascii=True))
    st.iframe(html, height=86 * len(meses) + 205, alt="Grafo interativo das trajetórias forward")

    tabela_aberturas = pd.DataFrame(np.take_along_axis(candidatos, indices, axis=1),
                                  columns=[f"Abertura {i + 1}" for i in range(indices.shape[1])])
    tabela_forwards = pd.DataFrame(np.take_along_axis(candidatos, caminhos, axis=1),
                                 columns=[f"F{i + 1}" for i in range(caminhos.shape[1])])
    for tabela in (tabela_aberturas, tabela_forwards):
        tabela.insert(0, "Mês", meses)
    st.caption(f"Cada abertura sorteada tem probabilidade de 1/{indices.shape[1]} no mês.")
    exibir_tabela(tabela_aberturas, "Aberturas sorteadas (hm³/mês)", PREFIXO + "dados_aberturas")
    exibir_tabela(tabela_forwards, "Pente de forwards (hm³/mês)", PREFIXO + "pente")


def _fcf(resultado, seletor):
    meses = resultado.sistema["Meses"]
    mes = seletor("Mês da decisão", meses, key=PREFIXO + "mes_fcf")
    t = meses.index(mes)
    cortes = resultado.cortes[t + 1]
    volumes = np.linspace(VMIN, VMAX, 401)
    fig = go.Figure()
    fcf = np.zeros_like(volumes)
    if cortes:
        retas = pd.DataFrame({"a": c["a"][0], "b": c["b"], "iteracao": c["iteracao"]} for c in cortes)
        valores = retas.a.to_numpy()[:, None] * volumes + retas.b.to_numpy()[:, None]
        fcf = np.maximum(0, valores.max(axis=0))
    divisor, unidade = g.escala(fcf)
    if cortes:
        primeiro = retas.iteracao.min()
        fcf_primeiro = np.maximum(0, valores[retas.iteracao.eq(primeiro)].max(axis=0))
        fig.add_scatter(x=volumes, y=fcf_primeiro / divisor, name=f"FCF após backward {primeiro}",
                        mode="lines", line=dict(dash="dash", color=g.CORES["Custo"]),
                        hovertemplate=f"%{{y:,.4f}} {unidade}")
        distintas = retas.round({"a": 8, "b": 8}).groupby(["a", "b"], sort=False, as_index=False).agg(
            primeira_iteracao=("iteracao", "min"), ocorrencias=("iteracao", "size"),
        )
        x_cortes, y_cortes = [], []
        for a, b in distintas[["a", "b"]].itertuples(index=False, name=None):
            x_cortes.extend([VMIN, VMAX, None])
            y_cortes.extend([(a * VMIN + b) / divisor, (a * VMAX + b) / divisor, None])
        fig.add_scatter(x=x_cortes, y=y_cortes, name="Cortes de suporte", mode="lines",
                        line=dict(color="#B58D64", width=1), hoverinfo="skip")
    fig.add_scatter(x=volumes, y=fcf / divisor, name="FCF final", mode="lines",
                    line=dict(color=g.CORES["UHE Batalha"], width=3),
                    hovertemplate=f"%{{y:,.4f}} {unidade}")
    g.base(fig, f"FCF usada na decisão de {mes}", unidade)
    fig.update_xaxes(type="linear", title="Volume final (hm³)")
    fig.update_yaxes(rangemode="nonnegative")
    _grafico(fig)
    if cortes:
        tabela = distintas.rename(columns={"a": "Inclinação (R$/hm³)", "b": "Intercepto (R$)",
                                           "primeira_iteracao": "Primeira iteração", "ocorrencias": "Ocorrências"})
        exibir_tabela(tabela, "Cortes de suporte", PREFIXO + "cortes", casas=4)
    elif t == len(meses) - 1:
        st.caption("O custo futuro após o último mês é zero.")
    else:
        st.caption("Nenhum corte foi gerado para este mês.")


def _operacao(resultado, selecionado):
    forward = operacao_forward(resultado, selecionado)
    base = forward if resultado.operacao_media is None else resultado.operacao_media
    fonte = (f"Forward F{selecionado + 1} com os cortes finais" if resultado.operacao_media is None
             else f"Média das {resultado.numero_trajetorias} trajetórias da árvore")
    dados_graficos = base.assign(Cenário=f"F{selecionado + 1}") if base is forward else base
    st.caption(fonte)
    for fig in (
        g.geracao(dados_graficos, resultado.sistema), g.volumes(dados_graficos, resultado.sistema),
        g.custo(dados_graficos), g.movimentacao(dados_graficos, resultado.sistema),
    ):
        _grafico(fig)
    exibir_tabela(forward, f"Operação no forward F{selecionado + 1}", PREFIXO + "despacho")
    if resultado.operacao_media is not None:
        exibir_tabela(base, "Operação média na árvore", PREFIXO + "despacho_esperado")
    return base, fonte


def _resumo(resultado, p, base, fonte):
    zinf = resultado.historico["ZINF"].iloc[-1]
    custo = base["Custo imediato (R$)"].sum()
    resumo = [
        ("Base dos resultados", fonte),
        ("Período", f"{base['Mês'].iloc[0]} a {base['Mês'].iloc[-1]}"),
        ("Custo imediato total (R$)", g.moeda(custo)),
        ("Volume inicial (hm³)", g.moeda(p.volume_inicial)),
        ("Volume final do período (hm³)", g.moeda(base["VF UHE Batalha (hm³)"].iloc[-1])),
        ("Energia demandada (MWh)", g.moeda(base["Carga (MW)"].sum() * HORAS)),
    ]
    for coluna, rotulo in (
        ("Geração UHE Batalha (MW)", "Geração Batalha (MWh)"),
        ("ERB Candeias (MW)", "Geração Candeias (MWh)"),
        ("BBF Baliza (MW)", "Geração Baliza (MWh)"),
        ("Déficit (MW)", "Energia não atendida (MWh)"),
    ):
        resumo.append((rotulo, g.moeda(base[coluna].clip(lower=0).sum() * HORAS)))
    resumo.extend([
        ("Passagens forward", str(len(resultado.historico))),
        ("Cortes gerados", str(sum(map(len, resultado.cortes)))),
        ("Tempo de treinamento (s)", g.moeda(resultado.tempo_pdde)),
        ("ZINF final (R$)", g.moeda(zinf)),
    ])
    if resultado.otimo_exato is not None:
        resumo.extend([
            ("Ótimo exato da árvore (R$)", g.moeda(resultado.otimo_exato)),
            ("Gap verificado (R$)", g.moeda(max(0, custo - zinf))),
        ])
    exibir_tabela(pd.DataFrame(resumo, columns=["Indicador", "Valor"]), "Resumo final", PREFIXO + "resumo")
    with st.expander("Dados das usinas"):
        produtividade = f"{PRODUTIVIDADE:.4f}".replace(".", ",")
        st.write(f"Batalha · {g.moeda(VMIN)} a {g.moeda(VMAX)} hm³ · {produtividade} MW/(m³/s)"
                 f" · {g.moeda(ENGOLIMENTO)} m³/s · {g.moeda(POTENCIA_NOMINAL)} MW nominais")
        termicas = pd.DataFrame(UTEs).rename(columns={
            "Nome": "Usina", "Capac": "Capacidade (MW)", "CVU": "CVU (R$/MWh)",
        })
        st.dataframe(termicas, hide_index=True, width="stretch")


def render_pdde_batalha(numero, seletor, restaurar):
    st.caption("Notebook 02 · UHE Batalha, ERB Candeias e BBF Baliza · CVXOPT/GLPK")
    parametros, executar = _parametros(numero, seletor, restaurar)
    chave = PREFIXO + "resultado"
    if executar:
        p = parametros
        folhas = p.aberturas ** p.estagios
        por_iteracao = p.estagios * p.forwards + (p.estagios - 1) * p.forwards * p.aberturas
        if folhas <= LIMITE_GAP_TREINAMENTO:
            por_iteracao += sum(p.aberturas ** t for t in range(1, p.estagios + 1))
        if por_iteracao * p.iteracoes > 20_000:
            st.error("Reduza os forwards ou o limite de iterações para manter a simulação interativa.")
            return
        try:
            with st.spinner("Treinando a política e conferindo os custos…"):
                resultado = simular_pdde(p)
        except (RuntimeError, ValueError) as erro:
            st.error(f"A simulação não foi concluída. {erro}")
            return
        st.session_state[chave] = (p, resultado)
    if chave not in st.session_state:
        st.info("Confira os parâmetros no menu lateral e clique em Simular.")
        return

    p, resultado = st.session_state[chave]
    if p != parametros:
        st.warning("A tela mostra a última execução. Clique em Simular para aplicar os novos parâmetros.")
    indicadores = st.columns(4)
    indicadores[0].metric("ZINF final (R$)", g.moeda(resultado.historico["ZINF"].iloc[-1]))
    otimo = resultado.otimo_exato
    indicadores[1].metric("Ótimo exato da árvore (R$)", "—" if otimo is None else g.moeda(otimo))
    indicadores[2].metric("Passagens forward", len(resultado.historico))
    indicadores[3].metric("Tempo de treinamento (s)", g.moeda(resultado.tempo_pdde))
    if otimo is None:
        st.caption(f"Avaliação exata disponível para árvores de até {LIMITE_AVALIACAO_ARVORE} trajetórias.")
    convergencia, aberturas, fcf, operacao, resumo = st.tabs(
        ["Convergência", "Aberturas e forwards", "FCF e cortes", "Operação", "Resumo"],
    )
    with convergencia:
        _convergencia(resultado, p)
    with aberturas:
        _aberturas(resultado)
    with fcf:
        _fcf(resultado, seletor)
    with operacao:
        forward = seletor("Forward para detalhar", [f"F{i + 1}" for i in range(p.forwards)],
                          key=PREFIXO + "forward_operacao")
        base, fonte = _operacao(resultado, int(forward[1:]) - 1)
    with resumo:
        _resumo(resultado, p, base, fonte)
