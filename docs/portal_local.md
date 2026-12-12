# Portal local de contratos

Use CPython 3.12 a 3.15 de 64 bits, com venv e pip, um navegador e acesso à internet na primeira instalação. No Ubuntu, instale também o pacote python3-venv correspondente ao interpretador escolhido. Node.js, Power BI, ODBC e uv são dispensáveis para operar o portal.

## Abrir o portal

Baixe o artefato **contract-platform-local** de uma execução aprovada da CI do repositório. Extraia o arquivo e depois o ZIP interno `contract-platform-local.zip` em uma pasta nova e gravável. Mantenha juntos o launcher, a wheel e o arquivo de dependências. Não execute o script dentro do ZIP.

No Windows, use o PowerShell com o caminho da pasta extraída.

```powershell
py -3.14 -I "C:\Contratos\launch.py"
```

No Linux, use o terminal.

```sh
python3.14 -I "$HOME/contratos/launch.py"
```

Ajuste a versão do interpretador e o caminho conforme sua instalação. O launcher cria um ambiente privado em `.runtime`, instala as dependências fixadas com verificação de hashes e confere a instalação. Aguarde a abertura de http://127.0.0.1:8000/. Mantenha o terminal aberto. Se o navegador não abrir, copie o endereço impresso. Use `--no-browser` para abertura manual, `--port 8010` se a porta estiver ocupada ou `--prepare-only` para instalar sem abrir o serviço. Encerre com Ctrl+C antes de abrir outra instância.

## Primeiro cenário

Sem publicação ativa, abra **Dados e execuções**. Informe o token de operação exibido no terminal. Se definiu `CONTRACT_PLATFORM_API_TOKEN`, use esse valor. Não compartilhe o token. Clique em **Preencher demonstração** e confira o cenário `demonstracao`, 20 empresas, seed 42, referência de 30/07/2026 e horizonte financeiro de 2022 a 2026. Clique em **Executar** e, ao concluir, **Abrir publicação**. Os identificadores de execução são novos a cada operação.

Os dados ficam em `.contract-platform` na pasta pessoal. Para usar outra raiz, defina `CONTRACT_PLATFORM_DATA_DIR` com caminho absoluto antes de executar o launcher. Reabrir usa o catálogo existente sem gerar outro cenário. Para repetir o exemplo, processe o snapshot existente ou escolha outro ID.

## Atualizar e resolver falhas

Encerre o serviço, faça backup da raiz de dados e extraia a nova distribuição em outra pasta. Rode o novo launcher mantendo a mesma raiz de dados. Uma mudança na wheel, nas dependências ou no Python prepara outro ambiente. Com os mesmos arquivos e interpretador, o launcher reutiliza a instalação concluída sem chamar pip. Se a instalação for interrompida, corrija a conexão ou permissões e execute novamente. Se o ambiente estiver danificado, extraia o ZIP original em uma pasta nova. Nunca remova a raiz de dados para reinstalar.

Uma mensagem de distribuição incompleta indica que a pasta precisa conter uma única wheel e o arquivo `requirements.txt`. Para erros de hash, obtenha novamente o artefato aprovado. Não desative a verificação. A instalação inicial depende do índice de pacotes e não é offline.

## Gerar a distribuição a partir do código

Para desenvolvimento, na raiz do repositório com Node 22.12 ou superior e uv 0.13.12 no PATH, execute os comandos abaixo com um Python compatível.

```sh
npm --prefix portal ci
npm --prefix portal run build
python tools/build_release.py
```

Use `dist/contract-platform-local.zip`. O script monta a wheel com os arquivos de produção em uma árvore temporária e exporta o lock sem dependências de desenvolvimento. O build Python direto do checkout continua disponível para uso da API e do CLI sem o frontend.
