import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { codeMessage } from '../../api/errors';
import { videoApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Job, Video } from '../../api/types';
import { ErrorNotice, Notice, ProgressBar } from '../../components/Feedback';
import { ConfirmDialog } from '../../components/Modal';
import { useCurrentUser } from '../auth/useAuth';

function useDeleteVideo(video: Video, onAccepted?: () => void) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => videoApi.remove(video.id),
    onSuccess: () => {
      onAccepted?.();
      void queryClient.invalidateQueries({ queryKey: keys.video(video.id) });
      void queryClient.invalidateQueries({ queryKey: keys.jobs(video.id) });
      void queryClient.invalidateQueries({ queryKey: keys.videos() });
    },
  });
}

/** "Danger zone" tab: deleting the whole video needs an explicit confirmation that spells out the scope. */
export function DeleteVideoSection({ video }: { video: Video }) {
  const user = useCurrentUser();
  const [open, setOpen] = useState(false);
  const [understood, setUnderstood] = useState(false);
  const remove = useDeleteVideo(video, () => setOpen(false));
  const allowed = user.role === 'ADMIN' || video.owner_id === user.id;

  if (!allowed) return <Notice>動画を削除できるのは、動画の所有者と管理者のみです。</Notice>;

  return (
    <div className="stack">
      <p>
        動画全体を削除します。文字起こしの版や画像を1つだけ削除したい場合は、それぞれの画面の削除ボタンを使ってください。
      </p>
      <div>
        <button
          type="button"
          className="btn btn-danger"
          onClick={() => {
            setUnderstood(false);
            remove.reset();
            setOpen(true);
          }}
          data-testid="delete-video"
        >
          この動画を削除…
        </button>
      </div>
      {open && (
        <ConfirmDialog
          title="動画を削除しますか？"
          confirmLabel="動画と関連データをすべて削除"
          danger
          busy={remove.isPending}
          confirmDisabled={!understood}
          onConfirm={() => remove.mutate()}
          onCancel={() => setOpen(false)}
        >
          <p>
            「<strong>{video.title}</strong>」について、次のものが<strong>すべて削除</strong>されます。元に戻すことはできません。
          </p>
          <ul data-testid="delete-scope">
            <li>元動画ファイルと再生用動画・サムネイル</li>
            <li>文字起こしの全ての版（{video.transcript_count} 版）と編集内容、質問・回答の整理</li>
            <li>全ての画像（{video.image_count} 枚：動画フレーム・AI生成画像・加工版）</li>
            <li>作成済みのZIPファイル</li>
          </ul>
          <p className="small muted">
            受付と同時に閲覧と新しい処理が停止し、実行中の処理は中止されます。外部AIサービス側やバックアップに残るデータはこの操作では削除されません。
          </p>
          <label className="check">
            <input type="checkbox" checked={understood} onChange={(e) => setUnderstood(e.target.checked)} data-testid="delete-understood" />
            上記の範囲が削除されることを理解しました
          </label>
          <ErrorNotice error={remove.error} />
        </ConfirmDialog>
      )}
    </div>
  );
}

/** Shown instead of the editor once deletion has been accepted (DELETING) or has failed (DELETE_FAILED). */
export function DeletionStateView({ video, jobs }: { video: Video; jobs: Job[] }) {
  const user = useCurrentUser();
  const remove = useDeleteVideo(video);
  const allowed = user.role === 'ADMIN' || video.owner_id === user.id;
  const job = jobs.find((j) => j.type === 'DELETE_VIDEO') ?? null;
  const failed = video.deletion_state === 'DELETE_FAILED';

  return (
    <div className="stack">
      <Link to="/">← 動画一覧へ戻る</Link>
      <h1>{video.title}</h1>
      {failed ? (
        <Notice kind="error" testId="delete-failed">
          <p>
            <strong>削除に失敗しました。</strong>
            {job?.error_code ? `${codeMessage(job.error_code) ?? ''}（${job.error_code}）` : ''}
          </p>
          <p>一部のファイルやデータが残っている可能性があります。もう一度実行してください。</p>
          {allowed && (
            <button type="button" className="btn btn-danger btn-small" onClick={() => remove.mutate()} disabled={remove.isPending}>
              {remove.isPending ? '受付中…' : '削除を再実行'}
            </button>
          )}
        </Notice>
      ) : (
        <Notice kind="warn" testId="deleting">
          <p>
            <strong>この動画は削除処理中です。</strong>閲覧・編集・新しい処理は停止されています。
          </p>
          <ProgressBar value={job?.status === 'RUNNING' ? job.progress : null} label="削除の進捗" />
        </Notice>
      )}
      <ErrorNotice error={remove.error} />
    </div>
  );
}
