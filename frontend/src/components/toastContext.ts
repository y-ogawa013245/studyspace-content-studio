import { createContext, useContext } from 'react';

export interface ToastApi {
  success: (text: string) => void;
  /** Accepts an ApiError (mapped to Japanese) or a ready-made message. */
  error: (error: unknown) => void;
}

export const ToastContext = createContext<ToastApi | null>(null);

export function useToast(): ToastApi {
  const api = useContext(ToastContext);
  if (!api) throw new Error('ToastProvider is missing');
  return api;
}
