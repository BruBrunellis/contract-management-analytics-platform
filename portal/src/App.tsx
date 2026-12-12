import {
  CalendarDays, ChevronDown, Database, DollarSign, FileText, LayoutDashboard, Menu, ShieldCheck,
  UsersRound, X,
} from 'lucide-react';
import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { ContractDetail } from './ContractDetail';
import { Contracts } from './Contracts';
import { Execucoes } from './Execucoes';
import { Quality, QualityJob } from './Quality';
import type { AlterarFiltros } from './Filters';
import { Mensagem } from './Status';
import { calendar, useQuery } from './api';
import type { Publication } from './api';

const CategoryDashboard = lazy(() => import('./CategoryDashboard'));
const Spending = lazy(() => import('./Spending'));
const Suppliers = lazy(() => import('./Suppliers'));

const navegacao = [
  { path: '/categorias', label: 'Visão de Categoria', icon: LayoutDashboard },
  { path: '/contratos', label: 'Contratos', icon: FileText },
  { path: '/spending', label: 'Spending', icon: DollarSign },
  { path: '/fornecedores', label: 'Fornecedores', icon: UsersRound },
  { path: '/qualidade', label: 'Qualidade', icon: ShieldCheck },
  { path: '/dados-e-execucoes', label: 'Dados e execuções', icon: Database },
];

function Navegacao({ search, fechar }: { search: string; fechar?: () => void }) {
  return <>
    <div className="brand">Contratos</div>
    <nav aria-label="Navegação principal">
      {navegacao.map(({ path, label, icon: Icon }) => (
        <NavLink key={path} to={{ pathname: path, search }} onClick={fechar}>
          <Icon size={18} aria-hidden="true" /> <span>{label}</span>
        </NavLink>
      ))}
    </nav>
  </>;
}

export function App() {
  const localizacao = useLocation();
  const navegar = useNavigate();
  const [filtros, definirFiltros] = useSearchParams();
  const [operationToken, setOperationToken] = useState('');
  const { estado, repetir } = useQuery<Publication[]>('/api/publications');
  const publicacoes = estado.status === 'ready' ? estado.data : [];
  const ativa = publicacoes.find((item) => item.active);
  const id = filtros.get('publication_id');
  const selecionada = publicacoes.find((item) => item.publication_id === id);
  const dialog = useRef<HTMLDialogElement>(null);
  const conteudo = useRef<HTMLElement>(null);

  useEffect(() => {
    // No primeiro uso, a atualização do catálogo pode terminar junto com o
    // clique em "Abrir publicação". Só a página de análise precisa fixar o ID.
    if (!id && ativa && localizacao.pathname !== '/dados-e-execucoes') {
      definirFiltros((anteriores) => {
        const parametros = new URLSearchParams(anteriores);
        parametros.set('publication_id', ativa.publication_id);
        return parametros;
      }, { replace: true });
    }
  }, [id, ativa, definirFiltros, localizacao.pathname]);
  useEffect(() => {
    const atualizar = () => repetir();
    window.addEventListener('focus', atualizar);
    return () => window.removeEventListener('focus', atualizar);
  }, [repetir]);
  useEffect(() => {
    dialog.current?.close();
    if (conteudo.current) conteudo.current.scrollTop = 0;
  }, [localizacao.pathname]);
  useEffect(() => {
    const atual = navegacao.find((item) => localizacao.pathname === item.path
      || localizacao.pathname.startsWith(`${item.path}/`));
    document.title = atual ? `${atual.label} · Inteligência de Contratos` : 'Inteligência de Contratos';
  }, [localizacao.pathname]);

  const alterar: AlterarFiltros = (alteracoes) => {
    definirFiltros((anteriores) => {
      const parametros = new URLSearchParams(anteriores);
      for (const [campo, valor] of Object.entries(alteracoes)) {
        parametros.delete(campo);
        for (const item of typeof valor === 'string' ? [valor] : valor ?? []) {
          if (item) parametros.append(campo, item);
        }
      }
      return parametros;
    });
  };

  function selecionar(publication_id: string) {
    const pub = publicacoes.find((item) => item.publication_id === publication_id);
    const corte = filtros.get('cutoff_date');
    alterar({ publication_id, cutoff_date: pub && corte && corte <= pub.as_of_date ? corte : null });
  }

  function abrirPublicacao(publicacao: Publication) {
    const parametros = new URLSearchParams(filtros);
    const corte = parametros.get('cutoff_date');
    if (corte && corte > publicacao.as_of_date) parametros.delete('cutoff_date');
    parametros.set('publication_id', publicacao.publication_id);
    repetir();
    navegar({ pathname: '/categorias', search: parametros.toString() });
  }

  const mensagem = estado.status === 'error'
    ? <Mensagem tipo="error" titulo="Publicações indisponíveis" descricao={estado.message} acao={repetir} />
    : estado.status === 'loading' || (!id && ativa)
      ? <Mensagem tipo="loading" titulo="Carregando publicações" />
      : id
        ? <Mensagem tipo="error" titulo="Publicação indisponível"
          descricao="Selecione uma publicação do catálogo para continuar." acao={repetir} />
        : <div className="message-panel empty">
          <strong>Nenhuma publicação ativa</strong>
          <p>Crie e publique um cenário em Dados e execuções. Para começar, use a demonstração com 20 empresas.</p>
          <Link to={{ pathname: '/dados-e-execucoes', search: localizacao.search }}>Abrir Dados e execuções</Link>
        </div>;

  return <div className="shell">
    <a className="skip-link" href="#conteudo">Ir para o conteúdo</a>
    <aside className="sidebar desktop-nav"><Navegacao search={localizacao.search} /></aside>
    <dialog ref={dialog} className="mobile-nav sidebar" aria-label="Menu de navegação">
      <button className="icon-button close-nav" type="button" aria-label="Fechar navegação"
        onClick={() => dialog.current?.close()}><X size={21} /></button>
      <Navegacao search={localizacao.search} fechar={() => dialog.current?.close()} />
    </dialog>
    <div className="work-area">
      <header className="workspace-header">
        <div className="mobile-heading">
          <button type="button" className="icon-button" aria-label="Abrir navegação"
            onClick={() => dialog.current?.showModal()}><Menu size={24} /></button>
          <div className="brand">Contratos</div>
        </div>
        <div className="header-context">
          {selecionada && <>
            <div className="context-date"><CalendarDays size={18} /><div><small>Data do snapshot</small>
              <strong>{calendar(selecionada.as_of_date)}</strong>
            </div></div>
            <div className="context-scenario"><small>Cenário</small><strong>{selecionada.scenario_id}</strong></div>
          </>}
        </div>
        <div className="header-publication">
          {selecionada && <div className="publication-status" title={selecionada.approved_at
            ? `Aprovada em ${calendar(selecionada.approved_at)}` : undefined}>
            <span className={`status-dot ${selecionada.active ? 'active' : ''}`} />
            {selecionada.active ? 'Publicação ativa' : 'Publicação histórica'}
            <code title={selecionada.publication_id}>{selecionada.publication_id.slice(0, 8)}</code>
          </div>}
          <label className="publication-select"><span className="sr-only">Publicação</span>
            <select value={selecionada?.publication_id ?? ''} onChange={(evento) => selecionar(evento.target.value)}>
              <option value="" disabled>Selecionar publicação</option>
              {publicacoes.map((item) => <option key={item.publication_id} value={item.publication_id}>
                {item.scenario_id} · {calendar(item.as_of_date)} · {item.publication_id.slice(0, 8)}
              </option>)}
            </select>
            <ChevronDown size={15} aria-hidden="true" />
          </label>
        </div>
      </header>
      <main id="conteudo" ref={conteudo} tabIndex={-1} className="route-content">
        <div className="content-width">
          <Routes>
            <Route path="/" element={<Navigate to={{ pathname: '/categorias', search: localizacao.search }} replace />} />
            <Route path="/categorias" element={selecionada
              ? <Suspense fallback={<Mensagem tipo="loading" titulo="Carregando Visão de Categoria" />}>
                <CategoryDashboard publication={selecionada} filtros={filtros} alterar={alterar} />
              </Suspense> : mensagem} />
            <Route path="/dados-e-execucoes" element={<Execucoes activePublication={ativa}
              token={operationToken} setToken={setOperationToken} refreshPublications={repetir}
              openPublication={abrirPublicacao} />} />
            <Route path="/contratos" element={selecionada
              ? <Contracts publication={selecionada} filtros={filtros} alterar={alterar} /> : mensagem} />
            <Route path="/contratos/:contractKey" element={selecionada
              ? <ContractDetail publication={selecionada} filtros={filtros} /> : mensagem} />
            <Route path="/spending" element={selecionada
              ? <Suspense fallback={<Mensagem tipo="loading" titulo="Carregando Spending" />}>
                <Spending publication={selecionada} filtros={filtros} alterar={alterar} />
              </Suspense> : mensagem} />
            <Route path="/fornecedores/:supplierKey?" element={selecionada
              ? <Suspense fallback={<Mensagem tipo="loading" titulo="Carregando Fornecedores" />}>
                <Suppliers publication={selecionada} filtros={filtros} alterar={alterar} />
              </Suspense> : mensagem} />
            <Route path="/qualidade" element={selecionada
              ? <Quality publicationId={selecionada.publication_id} /> : mensagem} />
            <Route path="/qualidade/execucoes/:jobId" element={<QualityJob />} />
            <Route path="*" element={<Mensagem tipo="empty" titulo="Página não encontrada" />} />
          </Routes>
        </div>
      </main>
    </div>
  </div>;
}
