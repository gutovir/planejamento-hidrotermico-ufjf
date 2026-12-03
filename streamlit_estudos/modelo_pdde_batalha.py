"""PDDE do notebook 02, com aberturas equiprováveis e forwards fixos."""

from dataclasses import dataclass
from random import Random
from time import perf_counter

import numpy as np
import pandas as pd

from dados import MESES, RAIZ, construir_sistema
from modelos_estudo import despacho_pddd, pl_unico_arvore, validar_trajetoria


CENARIOS = ("Pessimista", "Médio", "Otimista")
COLUNAS_AFLUENCIAS = [
    "pessimista_media_menos_1dp_m3_s", "media_m3_s", "otimista_media_mais_1dp_m3_s",
]
HORAS = 720
FATOR_VOLUME = HORAS * 3600 / 1e6
VMIN, VMAX = 430.05, 1781.61
PRODUTIVIDADE = 0.3323
ENGOLIMENTO = 147.02
POTENCIA_NOMINAL = 52.50
UTEs = (
    dict(Nome="ERB Candeias", Capac=17.0, CVU=118.93),
    dict(Nome="BBF Baliza", Capac=10.0, CVU=882.76),
)
LIMITE_GAP_TREINAMENTO = 81
LIMITE_AVALIACAO_ARVORE = 729


@dataclass(frozen=True)
class ParametrosPDDE:
    mes_inicial: int = 10
    estagios: int = 3
    aberturas: int = 3
    forwards: int = 10
    semente: int = 30
    iteracoes: int = 20
    tolerancia: float = 0.01
    volume_inicial: float = 966.619306809
    carga: float = 50.0
    custo_deficit: float = 8291.0


@dataclass
class ResultadoPDDE:
    sistema: dict
    candidatos: np.ndarray
    indices_aberturas: np.ndarray
    caminhos: np.ndarray
    historico: pd.DataFrame
    cortes: list
    operacao_media: pd.DataFrame | None
    otimo_exato: float | None
    tempo_pdde: float
    convergiu: bool

    @property
    def numero_trajetorias(self):
        meses, aberturas = self.indices_aberturas.shape
        return aberturas ** meses


def _sortear(p):
    if not 1 <= p.mes_inicial <= 12 or not 1 <= p.estagios <= 12:
        raise ValueError("Escolha um mês inicial e de 1 a 12 estágios.")
    if not 1 <= p.aberturas <= len(CENARIOS) or min(p.forwards, p.iteracoes) < 1:
        raise ValueError("Use de 1 a 3 aberturas e valores positivos para forwards e iterações.")
    if not np.isfinite(p.tolerancia) or p.tolerancia <= 0:
        raise ValueError("A tolerância deve ser positiva.")

    calendario = (p.mes_inicial - 1 + np.arange(p.estagios)) % 12
    vazoes = pd.read_csv(RAIZ / "dados_padronizados/batalha.csv")
    candidatos = vazoes[COLUNAS_AFLUENCIAS].to_numpy()[calendario]
    meses = [MESES[mes] for mes in calendario]
    rng = Random(p.semente)
    aberturas = np.array([rng.sample(range(len(CENARIOS)), p.aberturas) for _ in meses])
    # Cada entrada indica a posição da abertura na linha do mês.
    caminhos = np.array([[rng.randrange(p.aberturas) for _ in range(p.forwards)] for _ in meses])
    vazoes_sorteadas = np.take_along_axis(candidatos, aberturas, axis=1)
    hidro = dict(Nome="UHE Batalha", Vmin=VMIN, Vmax=VMAX, VI=p.volume_inicial,
                 percentual=100 * (p.volume_inicial - VMIN) / (VMAX - VMIN),
                 rho=PRODUTIVIDADE, qmax=min(ENGOLIMENTO, POTENCIA_NOMINAL / PRODUTIVIDADE),
                 Montante=[])
    sistema = construir_sistema(
        {"meses": meses, "afluencias": [vazoes_sorteadas]},
        p.carga, [hidro], UTEs, p.custo_deficit, horas=HORAS,
    )
    sistema["Meses"] = meses
    return sistema, candidatos, aberturas, caminhos


def _seguir_caminho(sistema, caminho, cortes):
    estado = [sistema["UHE"][0]["VI"]]
    resultados = []
    for t, abertura in enumerate(caminho):
        r = despacho_pddd(sistema, t, estado, abertura, cortes[t + 1])
        resultados.append(r)
        estado = r["vf"]
    validar_trajetoria(sistema, resultados, caminho)
    return resultados


def _avaliar_arvore(sistema, cortes):
    geral = sistema["DGer"]
    estados = [[sistema["UHE"][0]["VI"]]]
    etapas = []
    for t in range(geral["Nr_Est"]):
        resultados = [
            (c, despacho_pddd(sistema, t, estado, c, cortes[t + 1]))
            for estado in estados
            for c in range(geral["Nr_Cen"])
        ]
        etapas.append(resultados)
        estados = [r["vf"] for _, r in resultados]
    return etapas


def _linha_operacao(sistema, t, abertura, r):
    uhe = sistema["UHE"][0]
    return {
        "Mês": sistema["Meses"][t],
        "Afluência (m³/s)": uhe["Afl"][t][abertura] / FATOR_VOLUME,
        "Carga (MW)": sistema["DGer"]["Carga"][t],
        "VI UHE Batalha (hm³)": r["vi"][0],
        "VF UHE Batalha (hm³)": r["vf"][0],
        "VT UHE Batalha (hm³)": r["vt"][0],
        "VV UHE Batalha (hm³)": r["vv"][0],
        "Geração UHE Batalha (MW)": uhe["Prod"] * r["vt"][0],
        "ERB Candeias (MW)": r["gt"][0],
        "BBF Baliza (MW)": r["gt"][1],
        "Déficit (MW)": r["deficit"],
        "Custo imediato (R$)": r["ci"],
        "Custo futuro (R$)": r["futuro"],
    }


def operacao_forward(resultado, indice):
    caminho = resultado.caminhos[:, indice]
    resultados = _seguir_caminho(resultado.sistema, caminho, resultado.cortes)
    return pd.DataFrame(
        _linha_operacao(resultado.sistema, t, abertura, r)
        for t, (abertura, r) in enumerate(zip(caminho, resultados, strict=True))
    )


def simular_pdde(p):
    sistema, candidatos, aberturas, caminhos = _sortear(p)
    folhas = p.aberturas ** p.estagios
    cortes = [[] for _ in range(p.estagios + 1)]
    historico = []
    etapas = None
    convergiu = False
    inicio = perf_counter()
    for it in range(1, p.iteracoes + 1):
        trajetorias = [_seguir_caminho(sistema, caminho, cortes) for caminho in caminhos.T]
        custos = [sum(r["ci"] for r in traj) for traj in trajetorias]
        if folhas <= LIMITE_GAP_TREINAMENTO:
            etapas = _avaliar_arvore(sistema, cortes)
            raiz = [r for _, r in etapas[0]]
        else:
            raiz = [
                despacho_pddd(sistema, 0, [p.volume_inicial], c, cortes[1])
                for c in range(p.aberturas)
            ]
        zinf, zsup = np.mean([r["total"] for r in raiz]), np.mean(custos)
        meia_faixa = 1.96 * np.std(custos) / np.sqrt(p.forwards)
        linha = {
            "Iteração": it, "ZINF": zinf, "ZSUP amostral": zsup,
            "Faixa inferior": zsup - meia_faixa, "Faixa superior": zsup + meia_faixa,
        }
        historico.append(linha)
        if etapas is not None:
            custo_politica = sum(np.mean([r["ci"] for _, r in etapa]) for etapa in etapas)
            gap = custo_politica - zinf
            linha.update({"Custo da política": custo_politica, "Gap verificado (R$)": gap})
            if gap < -p.tolerancia:
                raise RuntimeError("Os cortes excederam o custo da política na árvore.")
            convergiu = gap <= p.tolerancia
        if convergiu or it == p.iteracoes:
            break

        for t in range(p.estagios - 1, 0, -1):
            for traj in trajetorias:
                estado = traj[t]["vi"]
                rs = [despacho_pddd(sistema, t, estado, c, cortes[t + 1]) for c in range(p.aberturas)]
                a = float(np.mean([r["gradiente"][0] for r in rs]))
                b = float(np.mean([r["total"] - r["gradiente"][0] * estado[0] for r in rs]))
                cortes[t].append({"a": [a], "b": b, "iteracao": it})
    tempo = perf_counter() - inicio

    media = otimo = None
    if folhas <= LIMITE_AVALIACAO_ARVORE:
        if etapas is None:
            etapas = _avaliar_arvore(sistema, cortes)
        medias = []
        for t, etapa in enumerate(etapas):
            tabela = pd.DataFrame(_linha_operacao(sistema, t, c, r) for c, r in etapa)
            medias.append({
                "Mês": sistema["Meses"][t], **tabela.mean(numeric_only=True).to_dict(),
                "P(déficit) (%)": 100 * tabela["Déficit (MW)"].gt(1e-6).mean(),
            })
        media = pd.DataFrame(medias)
        _, otimo = pl_unico_arvore(sistema, None, [1 / p.aberturas] * p.aberturas)
        tol = max(0.01, abs(otimo) * 1e-9)
        if max(linha["ZINF"] for linha in historico) > otimo + tol:
            raise RuntimeError("O ZINF ultrapassou o ótimo da árvore.")
        if media["Custo imediato (R$)"].sum() < otimo - tol:
            raise RuntimeError("O custo da política ficou abaixo do ótimo da árvore.")

    return ResultadoPDDE(
        sistema, candidatos, aberturas, caminhos, pd.DataFrame(historico), cortes, media, otimo, tempo, convergiu,
    )
