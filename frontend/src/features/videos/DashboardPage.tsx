import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { adminApi, videoApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { ProcessingState, Video, VideoListParams } from '../../api/types';
import { Badge, ErrorNotice, Loading } from '../../components/Feedback';
import { formatBytes, formatDuration, formatJst } from '../../lib/format';
import { PROCESSING_STATE_LABELS } from '../../lib/labels';
import { useCurrentUser } from '../auth/useAuth';
import { UploadPanel } from './UploadPanel';

const PAGE_SIZE = 20;

function needsPolling(video: Video): boolean {
  return video.processing_state === 'PROCESSING' || !video.playable || video.deletion_state === 'DELETING';
}

export function VideoStateBadges({ video }: { video: Video }) {
  const state = video.processing_state as ProcessingState;
  return (
    <>
      {video.deletion_state === 'DELETING' && <Badge tone="warn">削除中</Badge>}
      {video.deletion_state === 'DELETE_FAILED' && <Badge tone="danger">削除失敗</Badge>}
      {video.deletion_state === 'ACTIVE' && (
        <Badge tone={state === 'PROCESSING' ? 'info' : state === 'FAILED' ? 'danger' : 'neutral'}>
          {PROCESSING_STATE_LABELS[state] ?? video.processing_state}
        </Badge>
      )}
      {video.deletion_state === 'ACTIVE' && !video.playable && <Badge tone="warn">再生準備中</Badge>}
      {!video.has_audio && <Badge tone="neutral">音声なし</Badge>}
    </>
  );
}

function StorageSummary() {
  const storage = useQuery({ queryKey: keys.admin.storage, queryFn: adminApi.storage });
  if (!storage.data) return null;
  const s = storage.data;
  return (
    <p className="muted small" data-testid="storage-summary">
      動画 {s.video_count} 本・{formatBytes(s.video_bytes)}
      {s.max_storage_bytes ? ` / 上限 ${formatBytes(s.max_storage_bytes)}` : ''}・ディスク空き {formatBytes(s.free_disk_bytes)}
    </p>
  );
}

export function DashboardPage() {
  const user = useCurrentUser();
  const [form, setForm] = useState({ q: '', theme: '', performer: '', state: '' as ProcessingState | '' });
  const [params, setParams] = useState<VideoListParams>({ page: 1, page_size: PAGE_SIZE });

  const list = useQuery({
    queryKey: keys.videos(params),
    queryFn: () => videoApi.list(params),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => (query.state.data?.items.some(needsPolling) ? 3000 : false),
  });

  const apply = (next: typeof form) => {
    setForm(next);
    setParams({
      q: next.q.trim() || undefined,
      theme: next.theme.trim() || undefined,
      performer: next.performer.trim() || undefined,
      state: next.state || undefined,
      page: 1,
      page_size: PAGE_SIZE,
    });
  };

  const onSearch = (event: FormEvent) => {
    event.preventDefault();
    apply(form);
  };

  const page = list.data?.page ?? 1;
  const totalPages = list.data ? Math.max(1, Math.ceil(list.data.total / list.data.page_size)) : 1;

  return (
    <div className="stack">
      <div className="page-head">
        <h1>動画一覧</h1>
        {user.role === 'ADMIN' && <StorageSummary />}
      </div>

      <UploadPanel />

      <section className="card" aria-labelledby="list-heading">
        <h2 id="list-heading">アップロード済みの動画</h2>
        <form className="filters" onSubmit={onSearch} role="search">
          <label className="field">
            <span>キーワード（タイトル・テーマ・ファイル名・出演者）</span>
            <input value={form.q} onChange={(e) => setForm({ ...form, q: e.target.value })} maxLength={200} />
          </label>
          <label className="field">
            <span>テーマ</span>
            <input value={form.theme} onChange={(e) => setForm({ ...form, theme: e.target.value })} maxLength={200} />
          </label>
          <label className="field">
            <span>出演者ラベル（完全一致）</span>
            <input
              value={form.performer}
              onChange={(e) => setForm({ ...form, performer: e.target.value })}
              maxLength={50}
            />
          </label>
          <label className="field">
            <span>処理状態</span>
            <select
              value={form.state}
              onChange={(e) => apply({ ...form, state: e.target.value as ProcessingState | '' })}
            >
              <option value="">すべて</option>
              <option value="IDLE">{PROCESSING_STATE_LABELS.IDLE}</option>
              <option value="PROCESSING">{PROCESSING_STATE_LABELS.PROCESSING}</option>
              <option value="FAILED">{PROCESSING_STATE_LABELS.FAILED}</option>
            </select>
          </label>
          <div className="filters-actions">
            <button type="submit" className="btn btn-primary">
              検索
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => apply({ q: '', theme: '', performer: '', state: '' })}
            >
              条件をクリア
            </button>
          </div>
        </form>

        <ErrorNotice error={list.error} />
        {list.isLoading && <Loading />}
        {list.data && list.data.items.length === 0 && (
          <p className="muted">該当する動画はありません。上のフォームからアップロードしてください。</p>
        )}

        <ul className="video-grid">
          {list.data?.items.map((video) => (
            <li key={video.id} className="video-card" data-testid="video-card">
              <Link to={`/videos/${video.id}`} className="video-thumb" aria-label={`${video.title} を開く`}>
                {video.has_thumbnail ? (
                  <img src={videoApi.thumbnailUrl(video.id)} alt="" loading="lazy" />
                ) : (
                  <span className="video-thumb-empty">サムネイルなし</span>
                )}
                <span className="video-duration">{formatDuration(video.duration_ms)}</span>
              </Link>
              <div className="video-card-body">
                <Link to={`/videos/${video.id}`} className="video-title">
                  {video.title}
                </Link>
                <div className="muted small ellipsis" title={video.original_filename}>
                  {video.original_filename}
                </div>
                <div className="badges">
                  <VideoStateBadges video={video} />
                </div>
                <dl className="meta-list small">
                  <div>
                    <dt>アップロード</dt>
                    <dd>{formatJst(video.created_at)}</dd>
                  </div>
                  <div>
                    <dt>容量</dt>
                    <dd>{formatBytes(video.size_bytes)}</dd>
                  </div>
                  <div>
                    <dt>画像</dt>
                    <dd>{video.image_count} 枚</dd>
                  </div>
                  <div>
                    <dt>文字起こし</dt>
                    <dd>{video.transcript_count} 版</dd>
                  </div>
                  {video.theme && (
                    <div>
                      <dt>テーマ</dt>
                      <dd>{video.theme}</dd>
                    </div>
                  )}
                </dl>
              </div>
            </li>
          ))}
        </ul>

        {list.data && list.data.total > 0 && (
          <div className="pager">
            <button
              type="button"
              className="btn btn-small"
              disabled={page <= 1}
              onClick={() => setParams({ ...params, page: page - 1 })}
            >
              前へ
            </button>
            <span className="small">
              {page} / {totalPages} ページ（全 {list.data.total} 件）
            </span>
            <button
              type="button"
              className="btn btn-small"
              disabled={page >= totalPages}
              onClick={() => setParams({ ...params, page: page + 1 })}
            >
              次へ
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
