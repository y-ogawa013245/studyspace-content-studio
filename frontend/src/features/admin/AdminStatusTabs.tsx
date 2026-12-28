import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { codeMessage } from '../../api/errors';
import { adminApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { JobStatus } from '../../api/types';
import { Badge, ErrorNotice, JobStatusBadge, Loading, Notice } from '../../components/Feedback';
import { formatBytes, formatCost, formatDuration, formatJst } from '../../lib/format';
import { isActiveJob, JOB_STATUS_LABELS, JOB_TYPE_LABELS } from '../../lib/labels';
import { JobProgress } from '../editor/JobsPanel';

export function StorageTab() {
  const storage = useQuery({ queryKey: keys.admin.storage, queryFn: adminApi.storage });
  if (storage.isLoading) return <Loading />;
  if (!storage.data) return <ErrorNotice error={storage.error} />;
  const s = storage.data;
  const low = s.free_disk_bytes < s.min_free_disk_bytes;
  return (
    <div className="stack" data-testid="storage-tab">
      {low && <Notice kind="error">ディスクの空き容量が下限を下回っています。新しいアップロードや処理は拒否されます。</Notice>}
      <dl className="meta-list">
        <div>
          <dt>動画（元ファイル合計）</dt>
          <dd>
            {s.video_count} 本・{formatBytes(s.video_bytes)}
            {s.max_storage_bytes ? ` / 上限 ${formatBytes(s.max_storage_bytes)}` : '（上限は未設定）'}
          </dd>
        </div>
        <div>
          <dt>画像</dt>
          <dd>
            {s.image_count} 枚・{formatBytes(s.image_bytes)}
          </dd>
        </div>
        <div>
          <dt>ディスク上の素材データ（再生用動画・ZIP等を含む）</dt>
          <dd>{formatBytes(s.projects_bytes_on_disk)}</dd>
        </div>
        <div>
          <dt>一時ファイル</dt>
          <dd>{formatBytes(s.tmp_bytes_on_disk)}</dd>
        </div>
        <div>
          <dt>ディスク空き容量</dt>
          <dd>
            {formatBytes(s.free_disk_bytes)}（下限 {formatBytes(s.min_free_disk_bytes)}）
          </dd>
        </div>
        <div>
          <dt>アップロード上限（1本あたり）</dt>
          <dd>
            {formatBytes(s.max_upload_bytes)}・最長 {formatDuration(s.max_duration_seconds * 1000)}
          </dd>
        </div>
      </dl>
    </div>
  );
}

export function JobsTab() {
  const [status, setStatus] = useState<JobStatus | ''>('');
  const jobs = useQuery({
    queryKey: keys.admin.jobs(status),
    queryFn: () => adminApi.jobs(status),
    refetchInterval: (query) => (query.state.data?.some((job) => isActiveJob(job.status)) ? 3000 : false),
  });
  return (
    <div className="stack">
      <div className="toolbar">
        <label className="inline-field">
          <span className="small">状態</span>
          <select value={status} onChange={(event) => setStatus(event.target.value as JobStatus | '')} data-testid="admin-job-status">
            <option value="">すべて</option>
            {(Object.keys(JOB_STATUS_LABELS) as JobStatus[]).map((value) => (
              <option key={value} value={value}>
                {JOB_STATUS_LABELS[value]}
              </option>
            ))}
          </select>
        </label>
        <button type="button" className="btn btn-small" onClick={() => void jobs.refetch()} disabled={jobs.isFetching}>
          更新
        </button>
        <span className="muted small">直近200件。キャンセル・再実行は各動画の「処理履歴」から行えます。</span>
      </div>
      <ErrorNotice error={jobs.error} />
      {jobs.isLoading && <Loading />}
      {jobs.data && jobs.data.length === 0 && <p className="muted">該当するジョブはありません。</p>}
      {jobs.data && jobs.data.length > 0 && (
        <div className="table-wrap">
          <table className="table" data-testid="admin-jobs-table">
            <thead>
              <tr>
                <th>処理</th>
                <th>状態</th>
                <th>進捗</th>
                <th>試行</th>
                <th>受付</th>
                <th>開始</th>
                <th>終了</th>
                <th>エラー</th>
                <th>動画</th>
              </tr>
            </thead>
            <tbody>
              {jobs.data.map((job) => (
                <tr key={job.id}>
                  <td>{JOB_TYPE_LABELS[job.type] ?? job.type}</td>
                  <td>
                    <JobStatusBadge status={job.status} />
                  </td>
                  <td>
                    <JobProgress job={job} />
                  </td>
                  <td>{job.attempts}</td>
                  <td>{formatJst(job.created_at)}</td>
                  <td>{formatJst(job.started_at)}</td>
                  <td>{formatJst(job.finished_at)}</td>
                  <td className="small">
                    {job.error_code ? (
                      <>
                        {codeMessage(job.error_code) ?? ''}
                        <span className="muted">（{job.error_code}）</span>
                      </>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td>{job.video_id ? <Link to={`/videos/${job.video_id}`}>開く</Link> : <span className="muted small">削除済み</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export function HealthTab() {
  const health = useQuery({ queryKey: keys.admin.health, queryFn: adminApi.health, refetchInterval: 15_000 });
  if (health.isLoading) return <Loading />;
  if (!health.data) return <ErrorNotice error={health.error} />;
  const h = health.data;
  const failed = h.jobs_last_24h.FAILED ?? 0;
  const backlog = h.oldest_waiting_seconds > 600;
  return (
    <div className="stack" data-testid="health-tab">
      {h.disk_low && <Notice kind="error">ディスクの空き容量が下限を下回っています。</Notice>}
      {h.stale_running_jobs > 0 && (
        <Notice kind="error">
          応答が途絶えた実行中ジョブが {h.stale_running_jobs} 件あります。ワーカーが停止している可能性があります。
        </Notice>
      )}
      {backlog && <Notice kind="warn">10分以上待機しているジョブがあります。ワーカーの稼働状況を確認してください。</Notice>}
      {!h.disk_low && h.stale_running_jobs === 0 && !backlog && <Notice kind="success">異常は検出されていません。</Notice>}
      <dl className="meta-list">
        <div>
          <dt>直近24時間のジョブ</dt>
          <dd className="badges">
            {(Object.keys(JOB_STATUS_LABELS) as JobStatus[]).map((status) => (
              <Badge key={status} tone={status === 'FAILED' && failed > 0 ? 'danger' : 'neutral'}>
                {JOB_STATUS_LABELS[status]} {h.jobs_last_24h[status] ?? 0}
              </Badge>
            ))}
          </dd>
        </div>
        <div>
          <dt>最も長く待機しているジョブ</dt>
          <dd>{h.oldest_waiting_seconds > 0 ? `${Math.round(h.oldest_waiting_seconds)} 秒` : '待機なし'}</dd>
        </div>
        <div>
          <dt>ワーカーの最終応答</dt>
          <dd>{h.last_worker_heartbeat ? formatJst(h.last_worker_heartbeat) : '記録なし'}</dd>
        </div>
        <div>
          <dt>ディスク空き容量</dt>
          <dd>{formatBytes(h.free_disk_bytes)}</dd>
        </div>
      </dl>
      <p className="muted small">15秒ごとに自動更新されます。</p>
    </div>
  );
}

const USAGE_STATUS_LABELS: Record<string, string> = {
  RESERVED: '予約（実行中）',
  CONFIRMED: '確定',
  UNKNOWN: '結果不明（課金の可能性あり）',
  RELEASED: '取消（未使用）',
};

export function UsageTab() {
  const usage = useQuery({ queryKey: keys.admin.usage, queryFn: adminApi.usage });
  if (usage.isLoading) return <Loading />;
  if (!usage.data) return <ErrorNotice error={usage.error} />;
  const u = usage.data;
  return (
    <div className="stack" data-testid="usage-tab">
      <dl className="meta-list">
        <div>
          <dt>本日のAI画像生成</dt>
          <dd>
            {u.images_today} 枚 / 上限 {u.daily_limit} 枚
          </dd>
        </div>
        <div>
          <dt>今月の利用額（実績優先、なければ概算）</dt>
          <dd>
            {formatCost(u.cost_this_month, u.currency)} / 予算 {formatCost(u.monthly_budget, u.currency)}
          </dd>
        </div>
      </dl>
      <p className="muted small">日次・月次の区切りは日本時間です。概算と実績は別々に記録されます。</p>
      {u.records.length === 0 ? (
        <p className="muted">利用記録はまだありません。</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>日時</th>
                <th>提供元</th>
                <th>内容</th>
                <th>数量</th>
                <th>概算</th>
                <th>実績</th>
                <th>状態</th>
              </tr>
            </thead>
            <tbody>
              {u.records.map((record) => (
                <tr key={record.id}>
                  <td>{formatJst(record.created_at)}</td>
                  <td>{record.provider}</td>
                  <td>{record.operation === 'image_generation' ? '画像生成' : record.operation}</td>
                  <td>
                    {record.amount} {record.unit === 'image' ? '枚' : record.unit}
                  </td>
                  <td>{record.estimated_cost === null ? '不明' : formatCost(record.estimated_cost, record.currency)}</td>
                  <td>{record.actual_cost === null ? '—' : formatCost(record.actual_cost, record.currency)}</td>
                  <td>{USAGE_STATUS_LABELS[record.status] ?? record.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
