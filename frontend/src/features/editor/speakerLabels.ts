import { useCallback, useState } from 'react';

export const DEFAULT_SPEAKER_LABELS: readonly string[] = ['質問者', '回答者', '回答者2'];
const STORAGE_KEY = 'scs.speakerLabels';
const MAX_LABEL_LENGTH = 50;

function readStored(): string[] {
  try {
    const parsed: unknown = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? '[]');
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string') : [];
  } catch {
    return [];
  }
}

/** Labels the user added on this browser (role names such as 「保護者」, not transcript content). */
export function useCustomSpeakerLabels() {
  const [custom, setCustom] = useState<string[]>(readStored);

  const add = useCallback((raw: string): string | null => {
    const label = raw.trim().slice(0, MAX_LABEL_LENGTH);
    if (!label) return null;
    setCustom((current) => {
      if (current.includes(label) || DEFAULT_SPEAKER_LABELS.includes(label)) return current;
      const next = [...current, label];
      try {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      } catch {
        // storage unavailable: the label still works for this session
      }
      return next;
    });
    return label;
  }, []);

  return { custom, add };
}
