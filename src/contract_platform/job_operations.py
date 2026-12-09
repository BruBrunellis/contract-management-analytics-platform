"""Adaptadores das operações da plataforma para o executor de jobs."""

from datetime import date
from pathlib import Path

from .catalog import CatalogError, validar_id
from .contracts import ETL_MANIFEST_FILENAME, RAW_MANIFEST_FILENAME


class JobOperations:
    def __init__(self, fila, job):
        self.fila = fila
        self.catalogo = fila.catalogo
        self.paths = self.catalogo.paths
        self.job_id = job["job_id"]
        self.parametros = job["parameters"]
        self.entradas = job["inputs"]

    def _saida(self, **saidas):
        relativas = {
            nome: self.catalogo.caminho_relativo(valor) if isinstance(valor, Path) else valor
            for nome, valor in saidas.items()
        }
        self.fila.registrar_saidas(self.job_id, **relativas)

    def _caminho_raw(self, scenario_id, snapshot_id):
        scenario_id, snapshot_id = validar_id(scenario_id), validar_id(snapshot_id)
        caminho = self.paths.raw / scenario_id / snapshot_id / RAW_MANIFEST_FILENAME
        if caminho != self.catalogo.resolver_caminho(caminho):
            raise CatalogError(f"Diretório RAW redirecionado: {caminho}.")
        return caminho

    def _snapshot_entrada(self):
        if "raw_manifest_path" in self.entradas:
            caminho = self.catalogo.resolver_caminho(self.entradas["raw_manifest_path"])
            scenario_id, snapshot_id = self.catalogo.registrar_snapshot(caminho)
        else:
            scenario_id, snapshot_id = self.entradas["scenario_id"], self.entradas["snapshot_id"]
        return self.catalogo.snapshot(scenario_id, snapshot_id)

    def _dados_config(self, parametros=None):
        from .financial_horizon import HorizonteFinanceiro

        dados = (self.parametros if parametros is None else parametros).copy()
        if "data_referencia" in dados:
            dados["data_referencia"] = date.fromisoformat(dados["data_referencia"])
        if "horizonte_financeiro" in dados:
            dados["horizonte_financeiro"] = HorizonteFinanceiro.de_manifesto(
                dados["horizonte_financeiro"],
            )
        return dados

    def _gerar_raw(self, config, snapshot_id):
        from .generate_raw import gerar_snapshot_inicial

        caminho = self._caminho_raw(config.scenario_id, snapshot_id)
        with self.fila.etapa(self.job_id, "generate_raw", raw_manifest_path=caminho):
            gerar_snapshot_inicial(config, self.paths.raw, snapshot_id)
            self.catalogo.registrar_snapshot(caminho)
            self._saida(raw_manifest_path=caminho, scenario_id=config.scenario_id,
                        snapshot_id=snapshot_id)
        return caminho

    def gerar(self):
        from .generate_raw import RawGenerationConfig
        from .raw_snapshot_framework import novo_snapshot_id

        self._gerar_raw(RawGenerationConfig(**self._dados_config()), novo_snapshot_id())

    def atualizar(self):
        self._atualizar_raw(self._dados_config())

    def _atualizar_raw(self, dados):
        from .raw_snapshot_framework import novo_snapshot_id
        from .update_raw import RawUpdateConfig, atualizar_snapshot

        pai = self._snapshot_entrada()
        snapshot_id, scenario_id = novo_snapshot_id(), pai["scenario_id"]
        caminho = self._caminho_raw(scenario_id, snapshot_id)
        config = RawUpdateConfig(**dados)
        with self.fila.etapa(self.job_id, "update_raw", parent_manifest_path=pai["manifest_path"],
                            raw_manifest_path=caminho):
            atualizar_snapshot(pai["manifest_path"], config, self.paths.raw, snapshot_id)
            self.catalogo.registrar_snapshot(caminho)
            self._saida(raw_manifest_path=caminho, scenario_id=scenario_id, snapshot_id=snapshot_id)
        return caminho

    def _executar_etl(self, fonte, *, run_id=None, min_curated_match_rate=0.95,
                      financial_reconciliation_tolerance=0.0, etapas=("quality",),
                      reusar_execucao=None, fingerprint_esperado=None):
        from .curated.reconciliacoes_curated import CuratedQualityError
        from .etl_manifests import PLANO_FILENAME, manifesto_etapa, planejar
        from .etl_steps import ETAPAS
        from .run_etl import executar_plano, preparar_etl, validar_previa

        run_id = validar_id(run_id if run_id is not None else self.job_id)
        staging, curated = self.paths.staging / run_id, self.paths.curated / run_id
        for diretorio in (staging, curated):
            if diretorio != self.catalogo.resolver_caminho(diretorio):
                raise CatalogError(f"Diretório ETL redirecionado: {diretorio}.")
        manifesto = curated / ETL_MANIFEST_FILENAME
        arquivo_plano = curated / PLANO_FILENAME
        with self.fila.etapa(self.job_id, "plan_etl", input_raw_manifest_path=fonte,
                            pipeline_plan_path=arquivo_plano):
            caso = preparar_etl(
                fonte, data_dir=self.paths.root, pipeline_run_id=run_id,
                min_curated_match_rate=min_curated_match_rate,
                financial_reconciliation_tolerance=financial_reconciliation_tolerance,
            )
            plano = planejar(caso, etapas, reusar_execucao)
            validar_previa(plano, fingerprint_esperado)
            self._saida(pipeline_run_id=run_id)

        def observar(passo, caminho_plano):
            artefatos = {"step_manifest_path": manifesto_etapa(caso, passo.nome),
                         "pipeline_plan_path": caminho_plano}
            artefatos.update({f"output_{nome}": caso.caminho(nome) for nome in ETAPAS[passo.nome].saidas})
            if passo.nome == "quality":
                artefatos["etl_manifest_path"] = manifesto
            if passo.reuso is not None:
                origem = passo.reuso.manifesto["pipeline_run_id"]
                artefatos["source_step_manifest_path"] = (
                    self.paths.curated / origem / "steps" / f"{passo.nome}.json"
                )
            return self.fila.etapa(
                self.job_id, passo.nome, acao="reuse" if passo.reuso is not None else "execute",
                **artefatos,
            )

        try:
            resultado = executar_plano(caso, plano, observar=observar)
        except CuratedQualityError:
            self.catalogo.registrar_etl(manifesto)
            self._saida(etl_manifest_path=manifesto, pipeline_plan_path=arquivo_plano)
            raise
        self._saida(pipeline_plan_path=arquivo_plano)
        if resultado["arquivo_manifesto"] is not None:
            self.catalogo.registrar_etl(manifesto)
            self._saida(etl_manifest_path=manifesto)
        return run_id

    def etl(self):
        config = self.parametros.copy()
        run_id = config.pop("pipeline_run_id", None)
        self._executar_etl(self._snapshot_entrada()["manifest_path"], run_id=run_id, **config)

    def pipeline(self):
        from .raw_snapshot_framework import novo_snapshot_id
        from .run_pipeline import PipelineConfig, _config_raw, validar_config

        config = PipelineConfig(**self._dados_config())
        validar_config(config)
        snapshot_id = novo_snapshot_id()
        fonte = self._gerar_raw(_config_raw(config, f"pipeline_{snapshot_id}"), snapshot_id)
        self._executar_etl(
            fonte,
            min_curated_match_rate=config.min_curated_match_rate,
            financial_reconciliation_tolerance=config.financial_reconciliation_tolerance,
        )

    def publicar(self):
        if "etl_manifest_path" in self.entradas:
            manifesto = self.catalogo.resolver_caminho(self.entradas["etl_manifest_path"])
            # Registra a linhagem fornecida explicitamente em instalações anteriores ao catálogo.
            run_id = self.catalogo.registrar_etl(manifesto, importar_snapshot=True, verificar_raw=False)
        else:
            run_id = self.entradas["pipeline_run_id"]
        self._publicar_etl(run_id, self.parametros.get("database_path"))

    def _publicar_etl(self, run_id, destino=None):
        from .analytics.build_analytics import recriar_views
        from .analytics.publication import caminho_manifesto_analytics

        manifesto = self.catalogo.etl(run_id, verificar_raw=False)["manifest_path"]
        publication_id = self.job_id
        destino = destino or self.paths.analytics / publication_id / "contract_analytics.duckdb"
        destino = self.catalogo.resolver_caminho(destino)
        manifesto_analytics = caminho_manifesto_analytics(destino)
        self.catalogo.resolver_caminho(manifesto_analytics)
        with self.fila.etapa(self.job_id, "build_analytics", input_etl_manifest_path=manifesto,
                            database_path=destino, step_manifest_path=manifesto_analytics):
            if destino.exists() or manifesto_analytics.exists() or self.catalogo.destino_publicado(destino):
                raise FileExistsError(f"O arquivo analítico já existe: {destino}.")
            resultado = recriar_views(manifesto, destino, publication_id=publication_id)
        with self.fila.etapa(self.job_id, "promote_analytics", database_path=destino,
                            step_manifest_path=manifesto_analytics):
            self.catalogo.registrar_publicacao(run_id, destino, promover=True)
        self._saida(database_path=destino, analytics_manifest_path=manifesto_analytics,
                    publication_id=publication_id, views=resultado["views"])

    def operar_plataforma(self):
        from .generate_raw import RawGenerationConfig
        from .raw_snapshot_framework import novo_snapshot_id

        acao = self.parametros["action"]
        if acao in {"create", "create_dashboard"}:
            config = RawGenerationConfig(**self._dados_config(self.parametros["config"]))
            cenario = validar_id(config.scenario_id)
            pasta = self.paths.raw / cenario
            with self.fila.etapa(self.job_id, "check_scenario", raw_scenario_dir=pasta):
                if pasta != self.catalogo.resolver_caminho(pasta):
                    raise CatalogError(f"Diretório RAW redirecionado: {pasta}.")
                if cenario in self.catalogo.cenarios() or any(pasta.glob(f"*/{RAW_MANIFEST_FILENAME}")):
                    raise CatalogError(f"Cenário já existente: {cenario}. Selecione outro ID ou atualize o RAW.")
            fonte = self._gerar_raw(config, novo_snapshot_id())
        elif acao == "update_dashboard":
            fonte = self._atualizar_raw(self._dados_config(self.parametros["config"]))
        elif acao == "process":
            fonte = self._snapshot_entrada()["manifest_path"]
        else:
            raise ValueError(f"Ação da plataforma desconhecida: {acao}.")
        if acao != "create":
            run_id = self._executar_etl(fonte)
            self._publicar_etl(run_id)

    def importar(self):
        with self.fila.etapa(self.job_id, "import"):
            self._saida(**self.catalogo.importar_manifestos())


def executar_operacao(fila, job):
    operacoes = JobOperations(fila, job)
    {
        "generate_raw": operacoes.gerar,
        "update_raw": operacoes.atualizar,
        "run_etl": operacoes.etl,
        "run_pipeline": operacoes.pipeline,
        "build_analytics": operacoes.publicar,
        "import": operacoes.importar,
        "operate_platform": operacoes.operar_plataforma,
    }[job["operation"]]()
