import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { codeMessage } from '../../api/errors';
import { exportApi, imageApi, transcriptApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { ExportFormat, Job, Video } from '../../api/types';
import { ErrorNotice, JobStatusBadge, Notice } from '../../components/Feedback';
import { useToast } from '../../components/toastContext';
import { formatBytes, formatJst, parseUtc } from '../../lib/format';
import { isActiveJob } from '../../lib/labels';
import { JobProgress } from './JobsPanel';

const FORMATS: { id: ExportFormat; label: string }[] = [
  { id: 'txt', label: 'TXT' },
  { id: 'md', label: 'Markdown' },
  { id: 'srt', label: 'SRT' },
  { id: 'json', label: 'JSON' },
];

interface ExportPanelProps {
  video: Video;
  transcriptId: string | null;
  jobs: Job[];
  /** True while the open transcript has edits that are not saved yet (exports use the saved version). */
  hasUnsavedEdits: boolean;
}

export function ExportPanel({ video, transcriptId, jobs, hasUnsavedEdits }: ExportPanelProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [formats, setFormats] = useState<ExportFormat[]>(['md', 'txt']);
  const [includeTranscript, setIncludeTranscript] = useState(true);
  const [lastJobId, setLastJobId] = useState<string | null>(null);

  const exportsQuery = useQuery({ queryKey: keys.exports(video.id), queryFn: () => exportApi.list(video.id) });
  const images = useQuery({ queryKey: keys.images(video.id), queryFn: () => imageApi.list(video.id) });
  const selectedCount = (images.data ?? []).filter((image) => image.selection === 'SELECTED').length;
  const withTranscript = includeTranscript && transcriptId !== null;

  const create = useMutation({
    mutationFn: () =>
      exportApi.create(video.id, {
        transcript_id: withTranscript ? transcriptId : null,
        formats,
      }),
    onSuccess: (accepted) => {
      setLastJobId(accepted.job_id);
      toast.success('ZIPの作成を開始しました。');
      void queryClient.invalidateQueries({ queryKey: keys.jobs(video.id) });
    },
  });

  const toggleFormat = (id: ExportFormat) =>
    setFormats((current) => (current.includes(id) ? current.filter((f) => f !== id) : [...current, id]));

  const lastJob = jobs.find((job) => job.id === lastJobId) ?? null;
  const lastExportId = lastJob?.status === 'COMPLETED' && typeof lastJob.result.export_id === 'string' ? lastJob.result.export_id : null;
  const zipRunning = jobs.some((job) => job.type === 'EXPORT_ZIP' && isActiveJob(job.status));
  const nothingToExport = !withTranscript && selectedCount === 0;

  return (
    <div className="stack">
      {hasUnsavedEdits && (
        <Notice kind="warn">文字起こしに未保存の変更があります。出力には保存済みの内容が使われます。先に保存してください。</Notice>
      )}

      <section>
        <h3>文字起こしを個別にダウンロード</h3>
        {transcriptId ? (
          <div className="toolbar">
            {FORMATS.map((format) => (
              <a
                key={format.id}
                className="btn btn-small"
                href={transcriptApi.exportUrl(transcriptId, format.id)}
                download
                data-testid={`export-${format.id}`}
              >
                {format.label}
              </a>
            ))}
            <span className="muted small">現在表示している版が対象です。</span>
          </div>
        ) : (
          <p className="muted">文字起こしがまだありません。</p>
        )}
      </section>

      <section>
        <h3>ZIPでまとめてダウンロード</h3>
        <p className="muted small">
          文字起こしファイル、「採用」にした画像、出典一覧（manifest.json）をまとめます。元動画は含まれません。
        </p>
        <div className="toolbar">
          <label className="check">
            <input
              type="checkbox"
              checked={withTranscript}
              disabled={transcriptId === null}
              onChange={(event) => setIncludeTranscript(event.target.checked)}
            />
            表示中の文字起こしを含める
          </label>
          {FORMATS.map((format) => (
            <label key={format.id} className="check">
              <input
                type="checkbox"
                checked={formats.includes(format.id)}
                disabled={!withTranscript}
                onChange={() => toggleFormat(format.id)}
              />
              {format.label}
            </label>
          ))}
        </div>
        <p className="small">
          採用画像: <strong data-testid="selected-image-count">{selectedCount}</strong> 枚
        </p>
        <ErrorNotice error={create.error} />
        {nothingToExport && <p className="muted small">文字起こしを含めるか、画像を1枚以上「採用」にしてください。</p>}
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => create.mutate()}
          disabled={create.isPending || zipRunning || nothingToExport || formats.length === 0}
          data-testid="create-zip"
        >
          {zipRunning ? 'ZIPを作成中…' : 'ZIPを作成'}
        </button>

        {lastJob && (
          <div className="job-inline" data-testid="zip-job" data-status={lastJob.status}>
            <span>今回のZIP作成</span>
            <JobStatusBadge status={lastJob.status} />
            {isActiveJob(lastJob.status) && <JobProgress job={lastJob} />}
            {lastExportId && (
              <a className="btn btn-small btn-primary" href={exportApi.downloadUrl(lastExportId)} download data-testid="zip-download">
                ZIPをダウンロード
              </a>
            )}
            {lastJob.status === 'FAILED' && (
              <span className="text-danger small">
                {codeMessage(lastJob.error_code) ?? '作成に失敗しました。'}処理履歴から再実行できます。
              </span>
            )}
          </div>
        )}
      </section>

      <section>
        <h3>作成済みのZIP</h3>
        <ErrorNotice error={exportsQuery.error} />
        {exportsQuery.data && exportsQuery.data.length === 0 && <p className="muted">作成済みのZIPはありません。</p>}
        {exportsQuery.data && exportsQuery.data.length > 0 && (
          <div className="table-wrap">
            <table className="table" data-testid="exports-table">
              <thead>
                <tr>
                  <th>作成日時</th>
                  <th>サイズ</th>
                  <th>ダウンロード期限</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {exportsQuery.data.map((item) => {
                  const expired = parseUtc(item.expires_at).getTime() < exportsQuery.dataUpdatedAt;
                  return (
                    <tr key={item.id}>
                      <td>{formatJst(item.created_at)}</td>
                      <td>{formatBytes(item.size_bytes)}</td>
                      <td>{formatJst(item.expires_at)}</td>
                      <td>
                        {expired ? (
                          <span className="muted small">期限切れ</span>
                        ) : (
                          <a className="btn btn-small" href={exportApi.downloadUrl(item.id)} download>
                            ダウンロード
                          </a>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
