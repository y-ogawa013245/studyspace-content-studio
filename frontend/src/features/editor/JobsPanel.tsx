import { useMutation } from '@tanstack/react-query';
import { useState } from 'react';
import { codeMessage } from '../../api/errors';
import { jobApi } from '../../api/endpoints';
import type { Job } from '../../api/types';
import { JobStatusBadge, Notice, ProgressBar } from '../../components/Feedback';
import { ConfirmDialog } from '../../components/Modal';
import { useToast } from '../../components/toastContext';
import { formatJst } from '../../lib/format';
import { isActiveJob, JOB_TYPE_LABELS } from '../../lib/labels';

const CANCEL_NOTE = 'キャンセルしても外部APIの料金が取り消されるとは限りません。';

interface JobsPanelProps {
  jobs: Job[];
  canEdit: boolean;
  onChanged: () => void;
}

export function JobProgress({ job }: { job: Job }) {
  if (job.status === 'RUNNING') return <ProgressBar value={job.progress} />;
  if (job.status === 'WAITING' || job.status === 'CANCEL_REQUESTED') return <ProgressBar value={null} />;
  return <span className="muted small">—</span>;
}

/** Job history with cancel / retry. Shows states and error codes only — never transcript text or prompts. */
export function JobsPanel({ jobs, canEdit, onChanged }: JobsPanelProps) {
  const toast = useToast();
  const [cancelTarget, setCancelTarget] = useState<Job | null>(null);
  const [chargeTarget, setChargeTarget] = useState<Job | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);

  const cancel = useMutation({
    mutationFn: (job: Job) => jobApi.cancel(job.id),
    onSuccess: () => {
      toast.success('キャンセルを要求しました。');
      onChanged();
    },
    onError: (error) => toast.error(error),
    onSettled: () => setCancelTarget(null),
  });

  const retry = useMutation({
    mutationFn: ({ job, acknowledge }: { job: Job; acknowledge: boolean }) => jobApi.retry(job.id, acknowledge),
    onSuccess: () => {
      toast.success('再実行を受け付けました（新しいジョブとして実行されます）。');
      onChanged();
    },
    onError: (error) => toast.error(error),
    onSettled: () => setChargeTarget(null),
  });

  const requestCancel = (job: Job) => {
    if (job.type === 'GENERATE_IMAGE') setCancelTarget(job);
    else cancel.mutate(job);
  };

  const requestRetry = (job: Job) => {
    if (job.type === 'GENERATE_IMAGE' && job.error_code === 'EXTERNAL_OUTCOME_UNKNOWN') {
      setAcknowledged(false);
      setChargeTarget(job);
    } else {
      retry.mutate({ job, acknowledge: false });
    }
  };

  if (jobs.length === 0) return <p className="muted">処理履歴はまだありません。</p>;

  return (
    <div className="table-wrap">
      <table className="table" data-testid="jobs-table">
        <thead>
          <tr>
            <th>処理</th>
            <th>状態</th>
            <th>進捗</th>
            <th>試行</th>
            <th>受付</th>
            <th>終了</th>
            <th>エラー</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => {
            const cancellable =
              canEdit && (job.status === 'WAITING' || job.status === 'RUNNING') && !job.type.startsWith('DELETE_');
            const retryable = canEdit && (job.status === 'FAILED' || job.status === 'CANCELLED');
            return (
              <tr key={job.id} data-testid="job-row" data-type={job.type} data-status={job.status}>
                <td>{JOB_TYPE_LABELS[job.type] ?? job.type}</td>
                <td>
                  <JobStatusBadge status={job.status} />
                </td>
                <td>
                  <JobProgress job={job} />
                </td>
                <td>{job.attempts}</td>
                <td>{formatJst(job.created_at)}</td>
                <td>{formatJst(job.finished_at)}</td>
                <td className="small">
                  {job.error_code ? (
                    <>
                      {codeMessage(job.error_code) ?? '処理に失敗しました。'}
                      <span className="muted">（{job.error_code}）</span>
                    </>
                  ) : (
                    '—'
                  )}
                </td>
                <td>
                  <div className="row-actions">
                    {cancellable && (
                      <button
                        type="button"
                        className="btn btn-small"
                        onClick={() => requestCancel(job)}
                        disabled={cancel.isPending}
                      >
                        キャンセル
                      </button>
                    )}
                    {retryable && (
                      <button
                        type="button"
                        className="btn btn-small"
                        onClick={() => requestRetry(job)}
                        disabled={retry.isPending}
                        data-testid="job-retry"
                      >
                        再実行
                      </button>
                    )}
                    {!cancellable && !retryable && !isActiveJob(job.status) && <span className="muted small">—</span>}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {cancelTarget && (
        <ConfirmDialog
          title="AI画像生成をキャンセル"
          confirmLabel="キャンセルを要求"
          danger
          busy={cancel.isPending}
          onConfirm={() => cancel.mutate(cancelTarget)}
          onCancel={() => setCancelTarget(null)}
        >
          <Notice kind="warn">{CANCEL_NOTE}</Notice>
          <p>すでに外部サービスへ送信済みの場合、処理が止まらない・料金が発生することがあります。</p>
        </ConfirmDialog>
      )}

      {chargeTarget && (
        <ConfirmDialog
          title="二重課金の可能性があります"
          confirmLabel="了承して再実行"
          danger
          busy={retry.isPending}
          confirmDisabled={!acknowledged}
          onConfirm={() => retry.mutate({ job: chargeTarget, acknowledge: true })}
          onCancel={() => setChargeTarget(null)}
        >
          <Notice kind="error" testId="duplicate-charge-warning">
            前回のリクエストは結果を確認できないまま終了しました。<strong>外部AIサービス側ではすでに処理・課金されている可能性があります。</strong>
          </Notice>
          <p>
            再実行すると新しいリクエストが送信され、同じ内容に対して二重に料金が発生する場合があります。
            先に提供元の利用状況（管理画面など）を確認することをおすすめします。
          </p>
          <label className="check">
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(event) => setAcknowledged(event.target.checked)}
              data-testid="acknowledge-duplicate-charge"
            />
            前回分がすでに課金されている可能性を理解したうえで再実行する
          </label>
        </ConfirmDialog>
      )}
    </div>
  );
}
