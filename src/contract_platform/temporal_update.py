"""Simulação dos eventos RAW de um cenário entre duas datas de referência."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from heapq import heappop, heappush
from itertools import count

import pandas as pd
from dateutil.relativedelta import relativedelta

from .financial_horizon import HORIZONTE_LEGADO
from .generators import company_generator, contract_generator, risk_generator
from .generators.spending_generator import CENTROS_CUSTO_POR_CATEGORIA
from .raw_snapshot_framework import RawSnapshotError

UM_DIA = timedelta(days=1)
FIM_PREVISTO = "Vigência Fim Prevista"
CHAVES_RAW = {
    "empresas": ["CNPJ"],
    "homologacoes_risco": ["Id_Avaliacao_Risco"],
    "contratos": ["Cód_Contrato"],
    "aditamentos": ["Cód_Contrato", "Sequencia_Aditamento"],
    "pagamentos": ["Cód_Pagamento"],
}


def _data(linha, campo):
    try:
        return date.fromisoformat(str(linha[campo]))
    except (KeyError, ValueError) as erro:
        raise RawSnapshotError(f"Data inválida em {campo}: {linha.get(campo)}.") from erro


def _centavos(valor):
    try:
        return int((Decimal(str(valor)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except (ArithmeticError, ValueError) as erro:
        raise RawSnapshotError(f"Valor monetário inválido: {valor}.") from erro


def _contar_ids(df, coluna, prefixo):
    ids = df[coluna].astype("string").str.extract(rf"^{prefixo}(\d+)$", expand=False)
    return count(max(map(int, ids.dropna()), default=0) + 1)


def _chave_avaliacao(avaliacao):
    return avaliacao["Data_Avaliacao"], avaliacao["Id_Avaliacao_Risco"]


def _aprovada(avaliacao, dia):
    return (
        avaliacao is not None
        and avaliacao["Resultado_Homologacao"] == "Aprovada"
        and _data(avaliacao, "Data_Expiracao") >= dia
    )


@dataclass
class _Dia:
    avaliacoes: list = field(default_factory=list)
    primeiras_avaliacoes: dict = field(default_factory=dict)
    reavaliacoes: set = field(default_factory=set)
    transicoes: set = field(default_factory=set)
    inicios: set = field(default_factory=set)
    aditamentos: list = field(default_factory=list)
    aportes_candidatos: list = field(default_factory=list)
    pagamentos: list = field(default_factory=list)


@dataclass
class _Contrato:
    linha: dict
    inicio: date
    fim: date
    previsto: date
    total: int
    saldo: int
    renovacao: dict | None = None
    sequencia: int = 0

    @classmethod
    def carregar(cls, linha):
        inicio = _data(linha, "Vigência Inicio")
        fim = _data(linha, "Vigência Fim")
        previsto = _data(linha, FIM_PREVISTO) if pd.notna(linha.get(FIM_PREVISTO)) else fim
        valor = _centavos(linha["Valor_Original"])
        return cls(linha, inicio, fim, previsto, valor, valor)

    @property
    def codigo(self):
        return self.linha["Cód_Contrato"]

    @property
    def cnpj(self):
        return self.linha["CNPJ"]

    def ativo(self, dia):
        return self.linha["Status"] == "Ativo" and self.inicio <= dia <= self.fim

    def renovavel(self, dia):
        return (
            self.linha["Status"] == "Ativo"
            and self.linha["Tipo_Contrato"] == "Contrato Renovado"
            and self.fim < dia <= self.previsto
            and dia - self.fim == UM_DIA
        )

    def incorporar_aditamento(self, evento):
        valor = _centavos(evento["Valor"])
        self.total += valor
        self.saldo += valor
        if evento["Tipo_Aditamento"] == "Renovação":
            self.renovacao = evento

    def materializar(self):
        self.linha["Vigência Fim"] = self.fim.isoformat()
        if self.previsto > self.fim:
            self.linha[FIM_PREVISTO] = self.previsto.isoformat()
        self.linha["Valor_Total"] = self.total / 100
        self.linha["Saldo"] = self.saldo / 100
        return self.linha


def _ordenar_aditamento(evento):
    return evento["Cód_Contrato"], int(evento["Sequencia_Aditamento"])


class _AtualizacaoTemporal:
    def __init__(self, fontes, data_pai, config, rng, horizonte):
        self.fontes = fontes
        self.de = data_pai
        self.ate = config.data_referencia
        self.config = config
        self.rng = rng
        self.horizonte = horizonte
        self.registros = {nome: df.to_dict("records") for nome, df in fontes.items()}
        self.empresas = {linha["CNPJ"]: linha for linha in self.registros["empresas"]}
        self.contratos = {}
        self.contratos_por_cnpj = defaultdict(list)
        self.ultimas = {}
        self.reavaliados = set()
        self.sem_avaliacao = []
        self.movimentos_futuros = defaultdict(list)
        self.fluxos_apos_janela = defaultdict(lambda: defaultdict(int))
        self.renovacoes_programadas = defaultdict(list)
        self.agenda = {}
        self.datas = []
        self.ids_risco = _contar_ids(fontes["homologacoes_risco"], "Id_Avaliacao_Risco", "RSK")
        self.ids_contrato = _contar_ids(fontes["contratos"], "Cód_Contrato", "CS")
        self.ids_pagamento = _contar_ids(fontes["pagamentos"], "Cód_Pagamento", "PAG")

    def _dia(self, data):
        if data not in self.agenda:
            self.agenda[data] = _Dia()
            heappush(self.datas, data)
        return self.agenda[data]

    def _registrar_contrato(self, linha):
        contrato = _Contrato.carregar(linha)
        self.contratos[contrato.codigo] = contrato
        self.contratos_por_cnpj[contrato.cnpj].append(contrato)
        return contrato

    def _acompanhar_expiracao(self, avaliacao):
        if avaliacao["Resultado_Homologacao"] != "Aprovada":
            return
        expira = _data(avaliacao, "Data_Expiracao")
        if expira < self.ate:
            dia = max(self.de, expira) + UM_DIA
            self._dia(dia).reavaliacoes.add(avaliacao["CNPJ"])

    def _registrar_avaliacao(self, avaliacao):
        cnpj = avaliacao["CNPJ"]
        anterior = self.ultimas.get(cnpj)
        if anterior is None or _chave_avaliacao(avaliacao) > _chave_avaliacao(anterior):
            self.ultimas[cnpj] = avaliacao

    def _acompanhar_vigencia(self, contrato):
        if contrato.linha["Status"] == "Ativo" and contrato.fim < self.ate:
            dia = max(self.de, contrato.fim) + UM_DIA
            self._dia(dia).transicoes.add(contrato.codigo)

    def _preparar(self):
        self._dia(self.ate)
        for avaliacao in self.registros["homologacoes_risco"]:
            dia = _data(avaliacao, "Data_Avaliacao")
            if dia <= self.de:
                self._registrar_avaliacao(avaliacao)
            elif dia <= self.ate:
                self._dia(dia).avaliacoes.append(avaliacao)
            if dia <= self.ate:
                self._acompanhar_expiracao(avaliacao)

        for cnpj, empresa in self.empresas.items():
            if cnpj in self.ultimas:
                continue
            for periodo in self.horizonte.periodos:
                dia = risk_generator.data_disponibilidade(empresa, periodo)
                if dia is not None and self.de < dia <= self.ate:
                    self._dia(dia).primeiras_avaliacoes[cnpj] = periodo.ano

        for linha in self.registros["contratos"]:
            contrato = self._registrar_contrato(linha)
            if self.de < contrato.inicio <= self.ate:
                self._dia(contrato.inicio).inicios.add(contrato.codigo)

        for evento in sorted(
            self.registros["aditamentos"],
            key=lambda linha: (_data(linha, "Vigência_Inicio"), _ordenar_aditamento(linha)),
        ):
            contrato = self.contratos[evento["Cód_Contrato"]]
            sequencia = int(evento["Sequencia_Aditamento"])
            contrato.sequencia = max(contrato.sequencia, sequencia)
            dia = _data(evento, "Vigência_Inicio")
            if dia <= self.de:
                contrato.incorporar_aditamento(evento)
            else:
                self.movimentos_futuros[contrato.codigo].append((dia, f"aditamento {sequencia}"))
                if evento["Tipo_Aditamento"] == "Renovação":
                    self.renovacoes_programadas[contrato.codigo].append((dia, sequencia))
                if dia <= self.ate:
                    self._dia(dia).aditamentos.append(evento)
                else:
                    self.fluxos_apos_janela[contrato.codigo][dia] += _centavos(evento["Valor"])

        for evento in self.registros["pagamentos"]:
            contrato = self.contratos[evento["Cód_Contrato"]]
            dia = _data(evento, "Data_Pagamento")
            codigo = evento["Cód_Pagamento"]
            if evento["CNPJ"] != contrato.cnpj:
                raise RawSnapshotError(f"O pagamento {codigo} referencia outro fornecedor.")
            if dia <= self.de:
                contrato.saldo -= _centavos(evento["Valor_Pago"])
            else:
                self.movimentos_futuros[contrato.codigo].append((dia, f"pagamento {codigo}"))
                if dia <= self.ate:
                    self._dia(dia).pagamentos.append(evento)
                else:
                    self.fluxos_apos_janela[contrato.codigo][dia] -= _centavos(evento["Valor_Pago"])

        for contrato in self.contratos.values():
            if contrato.saldo < 0:
                raise RawSnapshotError(f"Saldo histórico negativo no contrato {contrato.codigo}.")
            if contrato.linha["Status"] != "Ativo":
                continue
            if contrato.renovacao is not None:
                contrato.fim = _data(contrato.renovacao, "Vigência_Fim")
                contrato.previsto = max(contrato.previsto, contrato.fim)
            elif contrato.linha["Tipo_Contrato"] == "Contrato Renovado":
                contrato.fim = min(contrato.fim, contrato.inicio + relativedelta(years=1) - UM_DIA)
            self._acompanhar_vigencia(contrato)

    def _entrada_fornecedores(self, dia):
        antigas = self.fontes["empresas"]
        matrizes = antigas.loc[antigas["Hierarquia"].eq("Matriz"), "CNPJ"].nunique()
        quantidade = round(matrizes * self.config.probabilidade_novos_fornecedores)
        if not quantidade:
            return []
        novas = company_generator.gerar_tabela_empresas(
            quantidade,
            self.config.percentual_matrizes_grandes_com_filiais,
            rng=self.rng,
            cnpjs_reservados=antigas["CNPJ"],
            horizonte=self.horizonte,
            data_referencia=dia,
        ).to_dict("records")
        for empresa in novas:
            empresa["Data_Entrada"] = dia.isoformat()
            self.empresas[empresa["CNPJ"]] = empresa
        self.registros["empresas"].extend(novas)
        return sorted(empresa["CNPJ"] for empresa in novas)

    def _avaliar(self, cnpj, dia, tipo, *, ano=None):
        avaliacao, motivo = risk_generator.avaliar_risco_na_data(
            self.empresas[cnpj], dia, next(self.ids_risco), horizonte=self.horizonte, ano=ano,
        )
        if avaliacao is None:
            self.sem_avaliacao.append({
                "cnpj": cnpj, "date": dia.isoformat(), "type": tipo, "reason": motivo,
            })
            return None
        self.registros["homologacoes_risco"].append(avaliacao)
        self._registrar_avaliacao(avaliacao)
        self._acompanhar_expiracao(avaliacao)
        return avaliacao

    def _atualizar_riscos(self, dia, agenda, novas):
        novas = set(novas)
        avaliacoes = sorted(agenda.avaliacoes, key=lambda av: (av["CNPJ"], av["Id_Avaliacao_Risco"]))
        for avaliacao in avaliacoes:
            self._registrar_avaliacao(avaliacao)
        for cnpj in sorted(novas.union(agenda.reavaliacoes, agenda.primeiras_avaliacoes)):
            ano = None
            if cnpj in novas or (cnpj not in self.ultimas and cnpj in agenda.primeiras_avaliacoes):
                tipo = "initial"
                ano = agenda.primeiras_avaliacoes.get(cnpj)
            else:
                atual = self.ultimas.get(cnpj)
                if (
                    cnpj in self.reavaliados or atual is None
                    or atual["Resultado_Homologacao"] != "Aprovada" or _aprovada(atual, dia)
                ):
                    continue
                self.reavaliados.add(cnpj)
                if self.rng.random() >= self.config.probabilidade_reavaliacao_risco:
                    continue
                tipo = "reassessment"
            nova = self._avaliar(cnpj, dia, tipo, ano=ano)
            if nova is not None:
                avaliacoes.append(nova)
        return avaliacoes

    def _encerrar_por_risco(self, dia, avaliacoes, agenda):
        renovacoes_materializadas = {
            evento["Cód_Contrato"] for evento in agenda.aditamentos
            if evento["Tipo_Aditamento"] == "Renovação"
        }
        negadas = {
            av["CNPJ"]: av for av in sorted(avaliacoes, key=_chave_avaliacao)
            if av["Resultado_Homologacao"] == "Reprovada" and av["Risco_Final"] == "Alto"
        }
        for cnpj, avaliacao in sorted(negadas.items()):
            for contrato in sorted(self.contratos_por_cnpj[cnpj], key=lambda item: item.codigo):
                renovacao_pendente = (
                    contrato.codigo in renovacoes_materializadas
                    and contrato.linha["Status"] == "Ativo"
                    and contrato.fim == dia - UM_DIA
                )
                if contrato.inicio >= dia or not (
                    contrato.ativo(dia) or contrato.renovavel(dia) or renovacao_pendente
                ):
                    continue
                self._validar_fim(contrato, dia)
                contrato.fim = dia - UM_DIA
                contrato.linha.update({
                    "Status": "Encerrado",
                    "Data_Encerramento": dia.isoformat(),
                    "Id_Avaliacao_Risco": avaliacao["Id_Avaliacao_Risco"],
                    "Data_Avaliacao_Risco": avaliacao["Data_Avaliacao"],
                    "Risco_Final": avaliacao["Risco_Final"],
                    "Motivo_Encerramento": "Homologação negada por risco final alto",
                })

    def _validar_fim(self, contrato, dia):
        for data, evento in self.movimentos_futuros[contrato.codigo]:
            if data >= dia:
                raise RawSnapshotError(
                    f"Contrato {contrato.codigo}: {evento} em {data} conflita com o fim da vigência em {dia}."
                )

    def _aplicar_renovacao(self, contrato, evento, dia):
        avaliacao = self.ultimas.get(contrato.cnpj)
        fim = _data(evento, "Vigência_Fim")
        if (
            contrato.linha["Status"] != "Ativo" or contrato.inicio >= dia
            or contrato.fim != dia - UM_DIA or not _aprovada(avaliacao, dia)
            or fim < dia or _centavos(evento["Valor"]) <= 0
        ):
            sequencia = evento["Sequencia_Aditamento"]
            raise RawSnapshotError(f"Renovação {sequencia} do contrato {contrato.codigo} inelegível em {dia}.")
        for data, sequencia in self.renovacoes_programadas[contrato.codigo]:
            if dia < data <= fim:
                raise RawSnapshotError(
                    f"Contrato {contrato.codigo}: renovação {sequencia} em {data} sobrepõe o ciclo de {dia}."
                )
        contrato.fim = fim
        contrato.previsto = max(contrato.previsto, contrato.fim)
        contrato.linha["Tipo_Contrato"] = "Contrato Renovado"
        contrato.linha["Risco_Final"] = avaliacao["Risco_Final"]
        contrato.incorporar_aditamento(evento)
        self._acompanhar_vigencia(contrato)

    def _gerar_renovacao(self, contrato, dia, agenda):
        ultimo_valor = (
            contrato.renovacao["Valor"] if contrato.renovacao is not None
            else contrato.linha["Valor_Original"]
        )
        ano_ciclo = dia.year - contrato.inicio.year + 1
        fim = min(contrato.previsto, contrato.inicio + relativedelta(years=ano_ciclo) - UM_DIA)
        valor = max(0.01, round(float(ultimo_valor) * self.rng.uniform(0.85, 1.15), 2))
        contrato.sequencia += 1
        evento = {
            "Cód_Contrato": contrato.codigo,
            "Tipo_Aditamento": "Renovação",
            "Vigência_Inicio": dia.isoformat(),
            "Vigência_Fim": fim.isoformat(),
            "Valor": valor,
            "Sequencia_Aditamento": contrato.sequencia,
        }
        self._aplicar_renovacao(contrato, evento, dia)
        self.registros["aditamentos"].append(evento)
        aportes, _, contrato.sequencia = contract_generator.gerar_aportes(
            contrato.codigo, dia, fim, valor, contrato.sequencia,
            self.rng.random() < contract_generator.PROBABILIDADE_OUTLIER,
            rng=self.rng, limite_data=self.ate,
        )
        for aporte in aportes:
            data_aporte = _data(aporte, "Vigência_Inicio")
            destino = agenda if data_aporte == dia else self._dia(data_aporte)
            destino.aportes_candidatos.append(aporte)

    def _aplicar_aporte(self, evento, dia, materializado):
        contrato = self.contratos[evento["Cód_Contrato"]]
        renovacao = contrato.renovacao
        if (
            evento["Tipo_Aditamento"] == "Aporte" and renovacao is not None and contrato.ativo(dia)
            and _aprovada(self.ultimas.get(contrato.cnpj), dia)
            and dia <= _data(evento, "Vigência_Fim") <= _data(renovacao, "Vigência_Fim")
            and _centavos(evento["Valor"]) > 0
        ):
            contrato.incorporar_aditamento(evento)
            if not materializado:
                self.registros["aditamentos"].append(evento)
        elif materializado:
            sequencia = evento["Sequencia_Aditamento"]
            raise RawSnapshotError(f"Aditamento {sequencia} do contrato {contrato.codigo} inelegível em {dia}.")

    def _contratar_e_aditar(self, dia, agenda):
        renovacoes = defaultdict(list)
        for evento in sorted(agenda.aditamentos, key=_ordenar_aditamento):
            if evento["Tipo_Aditamento"] == "Renovação":
                renovacoes[evento["Cód_Contrato"]].append(evento)
        for codigo in sorted(agenda.transicoes.union(renovacoes)):
            contrato = self.contratos[codigo]
            if codigo in renovacoes:
                for evento in renovacoes[codigo]:
                    self._aplicar_renovacao(contrato, evento, dia)
            elif contrato.renovavel(dia) and _aprovada(self.ultimas.get(contrato.cnpj), dia):
                self._gerar_renovacao(contrato, dia, agenda)
        for evento in sorted(agenda.aditamentos, key=_ordenar_aditamento):
            if evento["Tipo_Aditamento"] != "Renovação":
                self._aplicar_aporte(evento, dia, materializado=True)
        for evento in sorted(agenda.aportes_candidatos, key=_ordenar_aditamento):
            self._aplicar_aporte(evento, dia, materializado=False)
        for codigo in sorted(agenda.inicios):
            contrato = self.contratos[codigo]
            if not _aprovada(self.ultimas.get(contrato.cnpj), dia):
                raise RawSnapshotError(f"Contrato materializado {codigo} sem aprovação válida em {dia}.")
        if dia == self.ate:
            self._novos_contratos(dia)

    def _novos_contratos(self, dia):
        for cnpj, empresa in sorted(self.empresas.items()):
            avaliacao = self.ultimas.get(cnpj)
            if not _aprovada(avaliacao, dia):
                continue
            faturamento = risk_generator.faturamento_disponivel(
                empresa, dia, dia.year, horizonte=self.horizonte,
            )
            if (
                faturamento is None or faturamento <= 0
                or self.rng.random() >= self.config.probabilidade_novos_contratos
            ):
                continue
            self._contratar_fornecedor(empresa, avaliacao, dia, faturamento)

    def _contratar_fornecedor(self, empresa, avaliacao, dia, faturamento):
        gerador = contract_generator
        cnpj = empresa["CNPJ"]
        porte = empresa["Porte_Empresa"]
        quantidade = gerador.quantidade_contratos(porte, empresa["Hierarquia"], rng=self.rng)
        faixa_limite = (
            gerador.LIMITE_EXPOSICAO_OUTLIER if porte == "Grande" and quantidade > 5
            else gerador.LIMITE_EXPOSICAO_NORMAL
        )
        limites = {dia.year: round(faturamento * self.rng.uniform(*faixa_limite), 2)}
        exposicao = {dia.year: sum(
            _centavos(contrato.linha["Valor_Original"])
            for contrato in self.contratos_por_cnpj[cnpj] if contrato.inicio.year == dia.year
        ) / 100}
        for _ in range(quantidade):
            valor = gerador.calcular_valor_original(
                empresa, dia, quantidade, exposicao, limites, rng=self.rng, ano_base=dia.year,
            )
            if valor <= 0:
                break
            duracao = self.rng.randint(6, 120)
            previsto = dia + relativedelta(months=duracao) - UM_DIA
            renovavel = duracao >= 24 and self.rng.choice([True, False])
            fim = dia + relativedelta(years=1) - UM_DIA if renovavel else previsto
            escopo = gerador.selecionar_escopo(empresa["Razao_Social"], rng=self.rng)
            self._registrar_contrato({
                "Cód_Contrato": f"CS{next(self.ids_contrato):08d}",
                "Nome_Contrato": f"Contrato de {escopo} - {empresa['Razao_Social'].split()[0]}",
                "CNPJ": cnpj,
                "Fornecedor": empresa["Razao_Social"],
                "Escopo": escopo,
                "Vigência Inicio": dia.isoformat(),
                "Vigência Fim": fim.isoformat(),
                FIM_PREVISTO: previsto.isoformat(),
                "Valor_Original": valor,
                "Tipo_Contrato": "Contrato Renovado" if renovavel else "Novo Contrato",
                "Status": "Ativo",
                "Data_Avaliacao_Risco": "",
                "Risco_Final": avaliacao["Risco_Final"],
                "Motivo_Encerramento": "",
            })

    def _vencer(self, dia, agenda):
        for codigo in sorted(agenda.transicoes):
            contrato = self.contratos[codigo]
            if contrato.linha["Status"] == "Ativo" and contrato.fim < dia:
                self._validar_fim(contrato, dia)
                contrato.linha["Status"] = "Vencido"

    def _saldo_livre(self, contrato):
        saldo = livre = contrato.saldo
        for _, movimento in sorted(self.fluxos_apos_janela.get(contrato.codigo, {}).items()):
            saldo += movimento
            livre = min(livre, saldo)
        return max(0, livre)

    def _pagar(self, dia, agenda):
        eventos = sorted(agenda.pagamentos, key=lambda item: (item["Cód_Contrato"], item["Cód_Pagamento"]))
        for evento in eventos:
            contrato = self.contratos[evento["Cód_Contrato"]]
            valor = _centavos(evento["Valor_Pago"])
            if not contrato.ativo(dia) or not 0 < valor <= contrato.saldo:
                codigo = evento["Cód_Pagamento"]
                raise RawSnapshotError(f"Pagamento {codigo} inelegível ou acima do saldo em {dia}.")
            contrato.saldo -= valor
        if dia != self.ate:
            return
        for _, contrato in sorted(self.contratos.items()):
            if not contrato.ativo(dia) or self.rng.random() >= self.config.probabilidade_novos_pagamentos:
                continue
            livre = self._saldo_livre(contrato)
            if livre <= 0:
                continue
            valor = min(livre, max(1, round(contrato.total * self.rng.uniform(0.02, 0.10))))
            contrato.saldo -= valor
            escopo = contrato.linha["Escopo"]
            self.registros["pagamentos"].append({
                "Cód_Contrato": contrato.codigo,
                "CNPJ": contrato.cnpj,
                "Fornecedor": contrato.linha["Fornecedor"],
                "Cód_Pagamento": f"PAG{next(self.ids_pagamento):08d}",
                "Data_Pagamento": dia.isoformat(),
                "Valor_Pago": valor / 100,
                "Centro_Custo": CENTROS_CUSTO_POR_CATEGORIA.get(escopo, "CC-001"),
                "Categoria": escopo,
            })

    def executar(self):
        self._preparar()
        while self.datas:
            dia = heappop(self.datas)
            agenda = self.agenda.pop(dia)
            novas = self._entrada_fornecedores(dia) if dia == self.ate else []
            avaliacoes = self._atualizar_riscos(dia, agenda, novas)
            self._encerrar_por_risco(dia, avaliacoes, agenda)
            self._contratar_e_aditar(dia, agenda)
            self._vencer(dia, agenda)
            self._pagar(dia, agenda)

        for avaliacao in self.registros["homologacoes_risco"]:
            if avaliacao["Resultado_Homologacao"] == "Aprovada" and _data(avaliacao, "Data_Avaliacao") <= self.ate:
                avaliacao["Status_Homologacao"] = "Ativa" if _aprovada(avaliacao, self.ate) else "Expirada"
        self.registros["contratos"] = [contrato.materializar() for contrato in self.contratos.values()]
        fontes = {}
        for nome, registros in self.registros.items():
            df = pd.DataFrame(registros)
            fontes[nome] = df.reindex(columns=self.fontes[nome].columns.union(df.columns, sort=False))
        return fontes, self.sem_avaliacao


def evoluir_fontes(fontes, data_pai, config, rng, *, horizonte=HORIZONTE_LEGADO):
    """Executa a janela temporal em memória, antes de gravar qualquer artefato."""
    return _AtualizacaoTemporal(fontes, data_pai, config, rng, horizonte).executar()


def resumir_alteracoes(pai, filho, sem_avaliacao):
    """Conta chaves novas e registros existentes com mudanças de valor."""
    resumo = {}
    for nome, chaves in CHAVES_RAW.items():
        anteriores = pai[nome].set_index(chaves)
        atuais = filho[nome].set_index(chaves)
        existentes = atuais.index.intersection(anteriores.index)
        antigos = anteriores.reindex(index=existentes, columns=atuais.columns)
        novos = atuais.loc[existentes]
        iguais = antigos.eq(novos).fillna(False) | (antigos.isna() & novos.isna())
        resumo[nome] = {"added": len(atuais) - len(existentes), "changed": int((~iguais).any(axis=1).sum())}
    return {"sources": resumo, "skipped_risk_assessments": sem_avaliacao}
