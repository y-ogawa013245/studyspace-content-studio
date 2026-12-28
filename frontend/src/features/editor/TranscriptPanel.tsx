import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useRef, useState } from 'react';
import { jobApi, transcriptApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Job, Video } from '../../api/types';
import { ErrorNotice, JobStatusBadge, Loading, Notice, ProgressBar } from '../../components/Feedback';
import { ConfirmDialog } from '../../components/Modal';
import { useToast } from '../../components/toastContext';
import { formatJst } from '../../lib/format';
import { isActiveJob } from '../../lib/labels';
import { TranscriptEditor } from './TranscriptEditor';

interface TranscriptPanelProps {
  video: Video;
  jobs: Job[];
  /** Explicitly chosen version; null follows the newest one. */
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  currentMs: number;
  onSeek: (ms: number) => void;
  onUseForPrompt: (text: string) => void;
  onDirtyChange: (dirty: boolean) => void;
}

export function TranscriptPanel({
  video,
  jobs,
  selectedId,
  onSelect,
  currentMs,
  onSeek,
  onUseForPrompt,
  onDirtyChange: reportDirty,
}: TranscriptPanelProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const list = useQuery({ queryKey: keys.transcripts(video.id), queryFn: () => transcriptApi.list(video.id) });
  const [confirm, setConfirm] = useState<'rerun' | 'delete' | null>(null);
  const dirty = useRef(false);

  const versions = list.data ?? [];
  const current = versions.find((v) => v.transcript_id === selectedId) ?? versions[0] ?? null;
  const runningJob = jobs.find((job) => job.type === 'TRANSCRIBE' && isActiveJob(job.status));

  const refreshJobs = () => queryClient.invalidateQueries({ queryKey: keys.jobs(video.id) });

  const transcribe = useMutation({
    mutationFn: () => jobApi.create(video.id, { type: 'TRANSCRIBE' }),
    onSuccess: () => {
      toast.success('文字起こしを開始しました。');
      void refreshJobs();
    },
    onSettled: () => setConfirm(null),
  });

  const cancel = useMutation({
    mutationFn: (jobId: string) => jobApi.cancel(jobId),
    onSuccess: () => void refreshJobs(),
    onError: (error) => toast.error(error),
  });

  const remove = useMutation({
    mutationFn: (id: string) => transcriptApi.remove(id),
    onSuccess: () => {
      toast.success('この版の削除を受け付けました。');
      onSelect(null);
      void refreshJobs();
      void queryClient.invalidateQueries({ queryKey: keys.transcripts(video.id) });
    },
    onSettled: () => setConfirm(null),
  });

  const onDirtyChange = useCallback(
    (value: boolean) => {
      dirty.current = value;
      reportDirty(value);
      // While there are unsaved edits, stay on this version even if a newer one arrives.
      if (value && selectedId === null && current) onSelect(current.transcript_id);
    },
    [current, onSelect, reportDirty, selectedId],
  );

  const changeVersion = (id: string) => {
    if (dirty.current && !window.confirm('未保存の変更があります。破棄して別の版に切り替えますか？')) return;
    onSelect(id);
  };

  return (
    <section className="card transcript-panel" aria-labelledby="transcript-heading">
      <div className="panel-head">
        <h2 id="transcript-heading">文字起こし</h2>
        <div className="toolbar">
          {versions.length > 0 && current && (
            <label className="inline-field">
              <span className="small">版</span>
              <select
                value={current.transcript_id}
                onChange={(event) => changeVersion(event.target.value)}
                data-testid="transcript-version"
              >
                {versions.map((v, index) => (
                  <option key={v.transcript_id} value={v.transcript_id}>
                    {formatJst(v.created_at)} 作成・{v.provider}
                    {v.model ? `（${v.model}）` : ''}・rev {v.revision}
                    {index === 0 ? '・最新' : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
          {video.can_edit && (
            <button
              type="button"
              className={`btn btn-small${versions.length === 0 ? ' btn-primary' : ''}`}
              onClick={() => (versions.length === 0 ? transcribe.mutate() : setConfirm('rerun'))}
              disabled={!video.has_audio || Boolean(runningJob) || transcribe.isPending}
              data-testid="start-transcription"
            >
              {versions.length === 0 ? '文字起こしを開始' : '再文字起こし'}
            </button>
          )}
          {video.can_edit && current && (
            <button type="button" className="btn btn-small btn-danger-outline" onClick={() => setConfirm('delete')}>
              この版を削除
            </button>
          )}
        </div>
      </div>

      {!video.has_audio && (
        <Notice kind="warn">この動画には音声トラックがないため文字起こしはできません。静止画の抽出のみ利用できます。</Notice>
      )}
      <ErrorNotice error={transcribe.error ?? remove.error ?? list.error} />

      {runningJob && (
        <div className="job-inline" data-testid="transcription-running">
          <span>文字起こしを実行中</span>
          <JobStatusBadge status={runningJob.status} />
          <ProgressBar value={runningJob.status === 'RUNNING' ? runningJob.progress : null} />
          {video.can_edit && runningJob.status !== 'CANCEL_REQUESTED' && (
            <button
              type="button"
              className="btn btn-small"
              onClick={() => cancel.mutate(runningJob.id)}
              disabled={cancel.isPending}
            >
              キャンセル
            </button>
          )}
        </div>
      )}

      {list.isLoading && <Loading />}
      {list.data && versions.length === 0 && !runningJob && video.has_audio && (
        <p className="muted" data-testid="no-transcript">
          まだ文字起こしがありません。「文字起こしを開始」を押すと、日本語のタイムスタンプ付き文字起こしを作成します。
        </p>
      )}

      {current && (
        <TranscriptEditor
          key={current.transcript_id}
          transcriptId={current.transcript_id}
          videoId={video.id}
          canEdit={video.can_edit}
          currentMs={currentMs}
          onSeek={onSeek}
          onUseForPrompt={onUseForPrompt}
          onDirtyChange={onDirtyChange}
        />
      )}

      {confirm === 'rerun' && (
        <ConfirmDialog
          title="再文字起こし"
          confirmLabel="新しい版を作成"
          busy={transcribe.isPending}
          onConfirm={() => transcribe.mutate()}
          onCancel={() => setConfirm(null)}
        >
          <p>
            音声をもう一度認識し、<strong>新しい版</strong>として保存します。これまでの版と編集内容は上書きされず、
            版の選択から引き続き利用できます。
          </p>
        </ConfirmDialog>
      )}
      {confirm === 'delete' && current && (
        <ConfirmDialog
          title="文字起こしの版を削除"
          confirmLabel="この版を削除"
          danger
          busy={remove.isPending}
          onConfirm={() => remove.mutate(current.transcript_id)}
          onCancel={() => setConfirm(null)}
        >
          <p>
            {formatJst(current.created_at)} 作成の版（rev {current.revision}）を削除します。この版の編集内容と
            質問・回答の整理も削除され、元に戻せません。動画・画像・他の版は削除されません。
          </p>
        </ConfirmDialog>
      )}
    </section>
  );
}
