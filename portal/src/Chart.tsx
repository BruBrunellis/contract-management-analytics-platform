import {
  BarController, BarElement, CategoryScale, Chart as ChartJS, Filler,
  LineController, LineElement, LinearScale, PointElement, Tooltip,
} from 'chart.js';
import { useEffect, useRef, useState } from 'react';
import { compactMoney, money } from './api';
import type { Money } from './api';

ChartJS.register(BarController, BarElement, CategoryScale, Filler, LineController,
  LineElement, LinearScale, PointElement, Tooltip);

interface Serie {
  label: string;
  color: string;
  values: Money[];
}

export function Chart({ title, type, labels, series, orientation = 'horizontal' }: {
  title: string; type: 'line' | 'bar'; labels: string[]; series: Serie[];
  orientation?: 'horizontal' | 'vertical';
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [ocultas, setOcultas] = useState<string[]>([]);
  const temDados = series.some(({ values }) => values.some((valor) => valor !== null));
  useEffect(() => {
    if (!canvas.current || !temDados) return;
    const barras = type === 'bar';
    const horizontal = barras && orientation === 'horizontal';
    const tema = getComputedStyle(canvas.current);
    const tinta = tema.getPropertyValue('--ink').trim();
    const secundario = tema.getPropertyValue('--muted').trim();
    const linha = tema.getPropertyValue('--line').trim();
    const papel = tema.getPropertyValue('--paper').trim();
    const grafico = new ChartJS(canvas.current, {
      type,
      data: {
        labels,
        datasets: series.map((serie) => ({
          label: serie.label,
          data: serie.values.map((valor) => valor === null ? null : Number(valor)),
          backgroundColor: barras ? serie.color : `${serie.color}19`,
          borderColor: serie.color,
          borderRadius: 4,
          borderWidth: barras ? 0 : 2.5,
          maxBarThickness: horizontal ? 16 : 52,
          pointRadius: 3,
          pointHoverRadius: 5,
          pointBackgroundColor: papel,
          pointBorderColor: serie.color,
          fill: !barras,
          spanGaps: false,
          tension: 0.28,
          hidden: ocultas.includes(serie.label),
        })),
      },
      options: {
        animation: false,
        indexAxis: horizontal ? 'y' : 'x',
        maintainAspectRatio: false,
        resizeDelay: 120,
        interaction: { mode: 'index', intersect: false, axis: horizontal ? 'y' : 'x' },
        layout: { padding: { top: 12, right: 12 } },
        scales: {
          [horizontal ? 'x' : 'y']: {
            ticks: { callback: (valor) => compactMoney(Number(valor)), color: secundario, maxTicksLimit: 6 },
            grid: { color: linha },
            border: { display: false },
            beginAtZero: true,
          },
          [horizontal ? 'y' : 'x']: {
            ticks: { color: secundario, maxRotation: 0, autoSkip: !horizontal, padding: 7 },
            grid: { display: false },
            border: { display: false },
          },
        },
        plugins: {
          tooltip: {
            backgroundColor: tinta,
            padding: 12,
            callbacks: {
              label: (item) => `${item.dataset.label}: ${money(horizontal ? item.parsed.x : item.parsed.y)}`,
            },
          },
        },
      },
    });
    return () => grafico.destroy();
  }, [type, labels, series, ocultas, temDados, orientation]);

  if (!temDados) return <p className="empty chart-empty">Sem valores para os filtros selecionados.</p>;
  return <>
    <div className="chart-legend" aria-label="Séries do gráfico">
      {series.map((serie) => (
        <button key={serie.label} type="button" aria-pressed={!ocultas.includes(serie.label)}
          onClick={() => setOcultas((atuais) => atuais.includes(serie.label)
            ? atuais.filter((label) => label !== serie.label) : [...atuais, serie.label])}>
          <span className="swatch" style={{ backgroundColor: serie.color }} />
          {serie.label}
        </button>
      ))}
    </div>
    <div className="chart-canvas">
      <canvas ref={canvas} role="img" aria-label={`${title}. Dados disponíveis na tabela abaixo.`} />
    </div>
    <details className="chart-data">
      <summary>Ver dados do gráfico</summary>
      <div className="table-scroll">
        <table>
          <caption className="sr-only">{title}, em reais</caption>
          <thead><tr><th scope="col">Referência</th>{series.map((serie) => (
            <th key={serie.label} scope="col" className="numeric">{serie.label}</th>
          ))}</tr></thead>
          <tbody>{labels.map((label, indice) => (
            <tr key={label}><th scope="row">{label}</th>{series.map((serie) => (
              <td key={serie.label} className="numeric">{money(serie.values[indice])}</td>
            ))}</tr>
          ))}</tbody>
        </table>
      </div>
    </details>
  </>;
}
