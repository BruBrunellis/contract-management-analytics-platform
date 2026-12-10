import { useEffect, useRef, useState } from 'react';
import { compactMoney, money, nomeEscopo } from './api';
import type { AnnualTreemap as DadosMosaico, Money } from './api';

const cores = [
  { fundo: '#365f83', texto: '#ffffff' },
  { fundo: '#436c85', texto: '#ffffff' },
  { fundo: '#9bb9ca', texto: '#25282b' },
  { fundo: '#bfd0d9', texto: '#25282b' },
];

interface Bloco {
  nome: string;
  valor: Money;
  peso: number;
  ordem: number;
}

interface Retangulo {
  x: number;
  y: number;
  largura: number;
  altura: number;
}

function posicionar(blocos: Bloco[], retangulo: Retangulo): (Bloco & Retangulo)[] {
  if (!blocos.length) return [];
  if (blocos.length === 1) return [{ ...blocos[0], ...retangulo }];

  const total = blocos.reduce((soma, bloco) => soma + bloco.peso, 0);
  let divisao = 1;
  let parte = blocos[0].peso;
  // Dividir a área pelo lado mais longo e manter a proporção da soma de cada faixa.
  while (divisao < blocos.length - 1 && parte + blocos[divisao].peso <= total / 2) {
    parte += blocos[divisao].peso;
    divisao++;
  }
  const { x, y, largura, altura } = retangulo;
  const proporcao = parte / total;
  const esquerda = blocos.slice(0, divisao);
  const direita = blocos.slice(divisao);
  if (largura >= altura) {
    const corte = largura * proporcao;
    return [
      ...posicionar(esquerda, { x, y, largura: corte, altura }),
      ...posicionar(direita, { x: x + corte, y, largura: largura - corte, altura }),
    ];
  }
  const corte = altura * proporcao;
  return [
    ...posicionar(esquerda, { x, y, largura, altura: corte }),
    ...posicionar(direita, { x, y: y + corte, largura, altura: altura - corte }),
  ];
}

export function AnnualTreemap({ dados, nivel, ano, total }: {
  dados: DadosMosaico; nivel: string; ano: number; total: Money;
}) {
  const grafico = useRef<HTMLDivElement>(null);
  const [aspecto, definirAspecto] = useState(3);
  const itens = dados.items.map(({ name, contracted_value }, ordem) => ({
    nome: nomeEscopo(name), valor: contracted_value, peso: Number(contracted_value), ordem,
  }));
  const comArea = itens.filter(({ peso }) => peso > 0);
  const temArea = comArea.length > 0;
  useEffect(() => {
    if (!temArea || !grafico.current) return;
    const observer = new ResizeObserver(([entrada]) => {
      const { width, height } = entrada.contentRect;
      if (width && height) definirAspecto(width / height);
    });
    observer.observe(grafico.current);
    return () => observer.disconnect();
  }, [temArea]);
  const blocos = posicionar(comArea, { x: 0, y: 0, largura: aspecto, altura: 1 });

  return <section className="card treemap-card" aria-labelledby="treemap-title">
    <div className="panel-heading">
      <div>
        <h2 id="treemap-title">Valor contratado no ano</h2>
        <p>{nivel} · {ano}</p>
      </div>
      {total !== null && <span className="panel-total" title={money(total)}>{compactMoney(total)}</span>}
    </div>
    {temArea ? <div className="treemap-plot" ref={grafico} role="img"
      aria-label="Mosaico proporcional ao valor contratado no ano. Dados disponíveis na tabela abaixo.">
      {blocos.map(({ nome, valor, ordem, x, y, largura, altura }) => {
        const cor = cores[ordem % cores.length];
        return <div className="treemap-cell" key={ordem} title={`${nome} · ${money(valor)}`} style={{
          left: `${x / aspecto * 100}%`, top: `${y * 100}%`,
          width: `${largura / aspecto * 100}%`, height: `${altura * 100}%`,
          background: cor.fundo, color: cor.texto,
        }}>
          <div className="treemap-label"><span>{nome}</span><strong>{compactMoney(valor)}</strong></div>
        </div>;
      })}
    </div> : <p className="empty">
      {itens.length ? 'Sem valores positivos neste recorte.' : 'Sem contratações neste recorte.'}
    </p>}
    {temArea && itens.some(({ peso }) => peso < 0) &&
      <p className="treemap-note">A área representa os valores positivos. A tabela inclui os ajustes negativos.</p>}
    {itens.length > 0 && <details className="chart-data">
      <summary>Ver dados do mosaico</summary>
      <div className="table-scroll">
        <table>
          <caption className="sr-only">Valor contratado no ano, em reais</caption>
          <thead><tr><th scope="col">Referência</th><th scope="col" className="numeric">Contratado</th></tr></thead>
          <tbody>{itens.map(({ nome, valor, ordem }) => (
            <tr key={ordem}>
              <th scope="row">{nome}</th>
              <td className="numeric" data-value={valor ?? undefined}>{money(valor)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </details>}
  </section>;
}
