import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '../../api/client';
import { codeMessage } from '../../api/errors';
import { imageApi, transcriptApi, videoApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Job, Video } from '../../api/types';
import { ErrorNotice, Loading, Notice } from '../../components/Feedback';
import { Tabs } from '../../components/Tabs';
import { useToast } from '../../components/toastContext';
import { formatDuration, formatPosition } from '../../lib/format';
import { isActiveJob, JOB_TYPE_LABELS } from '../../lib/labels';
import { VideoStateBadges } from '../videos/DashboardPage';
import { AiGeneratePanel } from './AiGeneratePanel';
import { DeleteVideoSection, DeletionStateView } from './DeleteVideo';
import { ExportPanel } from './ExportPanel';
import { GalleryPanel } from './GalleryPanel';
import { JobsPanel } from './JobsPanel';
import { MetadataPanel } from './MetadataPanel';
import { TranscriptPanel } from './TranscriptPanel';
import { useVideoJobs } from './useVideoJobs';

type LowerTab = 'gallery' | 'ai' | 'export' | 'jobs' | 'info' | 'danger';

export function VideoEditorPage() {
  const { videoId } = useParams();
  if (!videoId) return null;
  return <VideoEditor key={videoId} videoId={videoId} />;
}

function VideoEditor({ videoId }: { videoId: string }) {
  const toast = useToast();
  const video = useQuery({
    queryKey: keys.video(videoId),
    queryFn: () => videoApi.get(videoId),
    refetchInterval: (query) => {
      const v = query.state.data;
      if (!v || query.state.status === 'error') return false;
      return !v.playable || v.processing_state === 'PROCESSING' || v.deletion_state === 'DELETING' ? 3000 : false;
    },
  });

  const onJobFinished = useCallback(
    (job: Job) => {
      const label = JOB_TYPE_LABELS[job.type] ?? job.type;
      if (job.status === 'COMPLETED') toast.success(`「${label}」が完了しました。`);
      else if (job.status === 'FAILED') {
        toast.error(`「${label}」に失敗しました。${codeMessage(job.error_code) ?? ''}処理履歴から再実行できます。`);
      } else if (job.status === 'CANCELLED') toast.success(`「${label}」をキャンセルしました。`);
    },
    [toast],
  );
  const { jobs, refresh: refreshJobs, error: jobsError } = useVideoJobs(videoId, onJobFinished);

  if (video.isLoading) return <Loading />;
  // A 404 wins over any cached copy: this is how a finished deletion shows up while we are polling.
  const gone = video.error instanceof ApiError && video.error.status === 404;
  if (gone || !video.data) {
    return (
      <div className="stack">
        <Link to="/">← 動画一覧へ戻る</Link>
        {gone ? (
          <Notice kind="info" testId="video-gone">
            この動画は存在しないか、削除済みです（または閲覧権限がありません）。
          </Notice>
        ) : (
          <ErrorNotice error={video.error} />
        )}
      </div>
    );
  }
  if (video.data.deletion_state !== 'ACTIVE') return <DeletionStateView video={video.data} jobs={jobs} />;

  return <EditorBody video={video.data} jobs={jobs} jobsError={jobsError} refreshJobs={() => void refreshJobs()} />;
}

interface EditorBodyProps {
  video: Video;
  jobs: Job[];
  jobsError: unknown;
  refreshJobs: () => void;
}

function EditorBody({ video, jobs, jobsError, refreshJobs }: EditorBodyProps) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const videoRef = useRef<HTMLVideoElement>(null);
  const [currentMs, setCurrentMs] = useState(0);
  const [playbackFailed, setPlaybackFailed] = useState(false);
  const [selectedTranscriptId, setSelectedTranscriptId] = useState<string | null>(null);
  const [transcriptDirty, setTranscriptDirty] = useState(false);
  const [tab, setTab] = useState<LowerTab>('gallery');
  const [aiPrompt, setAiPrompt] = useState('');

  // Shares the cache entry with TranscriptPanel; used here only to know which version is on screen.
  const transcripts = useQuery({ queryKey: keys.transcripts(video.id), queryFn: () => transcriptApi.list(video.id) });
  const shownTranscriptId =
    (transcripts.data?.find((t) => t.transcript_id === selectedTranscriptId) ?? transcripts.data?.[0])?.transcript_id ?? null;

  const seek = useCallback((ms: number) => {
    const element = videoRef.current;
    // +1 ms: land inside the segment rather than on the boundary with the previous one.
    if (element) element.currentTime = (ms + 1) / 1000;
    setCurrentMs(ms);
  }, []);

  const readPosition = () => {
    const element = videoRef.current;
    const ms = element ? Math.floor(element.currentTime * 1000) : currentMs;
    return Math.max(0, Math.min(ms, video.duration_ms - 1));
  };

  const extract = useMutation({
    mutationFn: (timestampMs: number) => imageApi.extract(video.id, timestampMs),
    onSuccess: (_accepted, timestampMs) => {
      toast.success(`${formatPosition(timestampMs)} の静止画を抽出しています。完了すると画像ギャラリーに追加されます。`);
      setTab('gallery');
      refreshJobs();
    },
    onError: (error) => toast.error(error),
  });

  const onUseForPrompt = useCallback(
    (text: string) => {
      setAiPrompt((current) => (current.trim() ? `${current}\n${text}` : text).slice(0, 2000));
      setTab('ai');
      toast.success('選択した発言を指示文欄に取り込みました。送信前に内容を確認し、個人情報を取り除いてください。');
    },
    [toast],
  );

  const activeJobs = jobs.filter((job) => isActiveJob(job.status)).length;
  const proxyJob = jobs.find((job) => job.type === 'PROXY_VIDEO');

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <Link to="/" className="small">
            ← 動画一覧へ戻る
          </Link>
          <h1 data-testid="video-title">{video.title}</h1>
        </div>
        <div className="badges">
          <VideoStateBadges video={video} />
          <span className="small muted">
            {formatDuration(video.duration_ms)}・画像 {video.image_count} 枚
          </span>
        </div>
      </div>

      <div className="editor-grid">
        <section className="card player-panel" aria-label="動画プレイヤー">
          {video.playable ? (
            <video
              ref={videoRef}
              className="player"
              src={videoApi.streamUrl(video.id)}
              poster={video.has_thumbnail ? videoApi.thumbnailUrl(video.id) : undefined}
              controls
              playsInline
              preload="metadata"
              onTimeUpdate={(event) => setCurrentMs(Math.floor(event.currentTarget.currentTime * 1000))}
              onSeeked={(event) => setCurrentMs(Math.floor(event.currentTarget.currentTime * 1000))}
              onError={() => setPlaybackFailed(true)}
              onLoadedData={() => setPlaybackFailed(false)}
              data-testid="player"
            />
          ) : (
            <div className="player player-placeholder" data-testid="player-preparing">
              <p>再生用の動画を準備しています。完了すると自動的に再生できるようになります。</p>
              {proxyJob?.status === 'FAILED' ? (
                <p className="text-danger small">
                  準備に失敗しました。{codeMessage(proxyJob.error_code) ?? ''}「処理履歴」から再実行してください。
                </p>
              ) : (
                <progress aria-label="再生準備中" />
              )}
            </div>
          )}
          {playbackFailed && video.playable && (
            <Notice kind="warn">
              このブラウザでは動画を再生できませんでした。通信状況を確認するか、別のブラウザでお試しください。文字起こしの編集や静止画の抽出は引き続き利用できます。
            </Notice>
          )}
          <div className="toolbar">
            <span className="small" data-testid="current-position">
              現在位置 {formatPosition(currentMs)} / {formatDuration(video.duration_ms)}
            </span>
            {video.can_edit && (
              <button
                type="button"
                className="btn btn-small btn-primary"
                onClick={() => extract.mutate(readPosition())}
                disabled={extract.isPending}
                data-testid="extract-frame"
              >
                現在位置から静止画を抽出
              </button>
            )}
          </div>
        </section>

        <TranscriptPanel
          video={video}
          jobs={jobs}
          selectedId={selectedTranscriptId}
          onSelect={setSelectedTranscriptId}
          currentMs={currentMs}
          onSeek={seek}
          onUseForPrompt={onUseForPrompt}
          onDirtyChange={setTranscriptDirty}
        />
      </div>

      <section className="card" aria-label="素材と操作">
        <Tabs<LowerTab>
          label="素材と操作"
          active={tab}
          onChange={setTab}
          tabs={[
            { id: 'gallery', label: `画像ギャラリー（${video.image_count}）` },
            { id: 'ai', label: 'AI画像生成' },
            { id: 'export', label: 'ダウンロード・ZIP' },
            { id: 'jobs', label: activeJobs > 0 ? `処理履歴（実行中 ${activeJobs}）` : '処理履歴' },
            { id: 'info', label: '動画情報・共有' },
            { id: 'danger', label: '削除' },
          ]}
        />
        <div className="tab-panel" role="tabpanel">
          {tab === 'gallery' && <GalleryPanel video={video} transcriptId={shownTranscriptId} onSeek={seek} />}
          {tab === 'ai' && <AiGeneratePanel video={video} prompt={aiPrompt} onPromptChange={setAiPrompt} />}
          {tab === 'export' && (
            <ExportPanel video={video} transcriptId={shownTranscriptId} jobs={jobs} hasUnsavedEdits={transcriptDirty} />
          )}
          {tab === 'jobs' && (
            <>
              <ErrorNotice error={jobsError} />
              <JobsPanel
                jobs={jobs}
                canEdit={video.can_edit}
                onChanged={() => {
                  refreshJobs();
                  void queryClient.invalidateQueries({ queryKey: keys.video(video.id) });
                }}
              />
            </>
          )}
          {tab === 'info' && <MetadataPanel key={video.id} video={video} />}
          {tab === 'danger' && <DeleteVideoSection video={video} />}
        </div>
      </section>
    </div>
  );
}
