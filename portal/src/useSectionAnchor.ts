import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';

export function useSectionAnchor(publicationId: string) {
  const { hash } = useLocation();
  useEffect(() => {
    if (!hash) return;
    const timer = setTimeout(() => {
      const destino = document.getElementById(hash.slice(1));
      destino?.focus({ preventScroll: true });
      destino?.scrollIntoView({ block: 'start' });
    }, 0);
    return () => clearTimeout(timer);
  }, [hash, publicationId]);
}
