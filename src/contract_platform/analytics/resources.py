"""Consultas SQL distribuídas com a camada analítica."""

from importlib.resources import files

SQL_DIR = files(__package__).joinpath("sql")
KPI_DIR = files(__package__).joinpath("kpis")


def arquivos_sql(diretorio):
    return sorted(
        (
            arquivo for arquivo in diretorio.iterdir()
            if arquivo.is_file() and arquivo.name.endswith(".sql")
        ),
        key=lambda arquivo: arquivo.name,
    )
