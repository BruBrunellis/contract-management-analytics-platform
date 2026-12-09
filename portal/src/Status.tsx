import { CircleAlert } from 'lucide-react';

export function Mensagem({ tipo, titulo, descricao, acao }: {
  tipo: 'loading' | 'error' | 'empty';
  titulo: string;
  descricao?: string;
  acao?: () => void;
}) {
  return <div className={`message-panel ${tipo}`} role={tipo === 'error' ? 'alert' : 'status'}>
    {tipo === 'loading' ? <span className="loading-indicator" /> : <CircleAlert size={24} />}
    <div><strong>{titulo}</strong>{descricao && <p>{descricao}</p>}</div>
    {acao && <button className="secondary-button" type="button" onClick={acao}>Tentar novamente</button>}
  </div>;
}
