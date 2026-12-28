import type { ReactNode } from 'react';
import { errorMessage } from '../api/errors';
import type { JobStatus } from '../api/types';
import { JOB_STATUS_LABELS } from '../lib/labels';

export function ErrorNotice({ error, children }: { error: unknown; children?: ReactNode }) {
  if (!error) return null;
  return (
    <div className="notice notice-error" role="alert">
      <span>{errorMessage(error)}</span>
      {children}
    </div>
  );
}

export function Notice({
  kind = 'info',
  children,
  testId,
}: {
  kind?: 'info' | 'warn' | 'error' | 'success';
  children: ReactNode;
  testId?: string;
}) {
  return (
    <div className={`notice notice-${kind}`} role={kind === 'error' ? 'alert' : 'status'} data-testid={testId}>
      {children}
    </div>
  );
}

export function Loading({ label = '読み込み中…' }: { label?: string }) {
  return (
    <p className="muted" role="status">
      {label}
    </p>
  );
}

/** `value` is 0..1, or null when the backend cannot know: then the bar is indeterminate (never a made-up %). */
export function ProgressBar({ value, label }: { value: number | null; label?: string }) {
  if (value === null) {
    return (
      <span className="progress-wrap">
        <progress aria-label={label ?? '進捗（不明）'} />
        <span className="muted small">進捗不明</span>
      </span>
    );
  }
  const percent = Math.round(Math.min(1, Math.max(0, value)) * 100);
  return (
    <span className="progress-wrap">
      <progress value={percent} max={100} aria-label={label ?? '進捗'} />
      <span className="small">{percent}%</span>
    </span>
  );
}

export function Badge({ tone = 'neutral', children, title }: { tone?: string; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  );
}

const STATUS_TONES: Record<string, string> = {
  WAITING: 'neutral',
  RUNNING: 'info',
  COMPLETED: 'success',
  FAILED: 'danger',
  CANCEL_REQUESTED: 'warn',
  CANCELLED: 'neutral',
};

export function JobStatusBadge({ status }: { status: string }) {
  const label = JOB_STATUS_LABELS[status as JobStatus] ?? status;
  return <Badge tone={STATUS_TONES[status] ?? 'neutral'}>{label}</Badge>;
}
