import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { userApi, videoApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Consent, ConsentFlags, Member, Permission, User, Video, VideoPatch } from '../../api/types';
import { ErrorNotice, Loading, Notice } from '../../components/Feedback';
import { useToast } from '../../components/toastContext';
import { formatBytes, formatDuration, formatJst, parseLabels } from '../../lib/format';
import { CONSENT_LABELS } from '../../lib/labels';
import { useCurrentUser } from '../auth/useAuth';

const CONSENT_FIELDS: { key: keyof ConsentFlags; label: string; help: string }[] = [
  { key: 'filming', label: '撮影の許可', help: '出演者（未成年の場合は保護者）から撮影の同意を得ているか' },
  { key: 'article_use', label: '記事利用の許可', help: '記事・Webサイトへの掲載に同意を得ているか' },
  { key: 'external_ai', label: '外部AI処理の許可', help: '外部のAIサービスで処理することに同意を得ているか（撮影・掲載の許可とは別です）' },
];

function sameList(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((value, index) => value === b[index]);
}

export function MetadataPanel({ video }: { video: Video }) {
  const user = useCurrentUser();
  const queryClient = useQueryClient();
  const toast = useToast();
  const canEdit = video.can_edit;
  const isOwnerOrAdmin = user.role === 'ADMIN' || video.owner_id === user.id;

  const [title, setTitle] = useState(video.title);
  const [theme, setTheme] = useState(video.theme);
  const [categories, setCategories] = useState(video.categories.join('、'));
  const [performers, setPerformers] = useState(video.performer_labels.join('、'));
  const [memo, setMemo] = useState(video.memo);
  const [consent, setConsent] = useState<ConsentFlags>(video.consent_flags);

  const save = useMutation({
    mutationFn: (body: VideoPatch) => videoApi.patch(video.id, body),
    onSuccess: (updated) => {
      queryClient.setQueryData(keys.video(video.id), updated);
      void queryClient.invalidateQueries({ queryKey: keys.videos() });
      void queryClient.invalidateQueries({ queryKey: ['images', 'preview', video.id] });
      toast.success('動画情報を保存しました。');
    },
  });

  const body: VideoPatch = {};
  const categoryList = parseLabels(categories);
  const performerList = parseLabels(performers);
  if (title.trim() !== video.title) body.title = title.trim();
  if (theme.trim() !== video.theme) body.theme = theme.trim();
  if (!sameList(categoryList, video.categories)) body.categories = categoryList;
  if (!sameList(performerList, video.performer_labels)) body.performer_labels = performerList;
  if (memo !== video.memo) body.memo = memo;
  if (isOwnerOrAdmin && CONSENT_FIELDS.some((field) => consent[field.key] !== video.consent_flags[field.key])) {
    body.consent_flags = consent;
  }
  const changed = Object.keys(body).length > 0;
  const labelsValid = [...categoryList, ...performerList].every((label) => label.length <= 50);
  const valid = title.trim().length > 0 && labelsValid && categoryList.length <= 30 && performerList.length <= 30;

  return (
    <div className="stack">
      <form
        className="stack"
        onSubmit={(event) => {
          event.preventDefault();
          if (changed && valid) save.mutate(body);
        }}
      >
        <div className="form-grid">
          <label className="field">
            <span>タイトル</span>
            <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required readOnly={!canEdit} data-testid="video-title-input" />
          </label>
          <label className="field">
            <span>インタビューテーマ</span>
            <input value={theme} onChange={(e) => setTheme(e.target.value)} maxLength={200} readOnly={!canEdit} placeholder="例: 英語の勉強法" />
          </label>
          <label className="field">
            <span>カテゴリ（「、」または「,」区切り・自由入力）</span>
            <input value={categories} onChange={(e) => setCategories(e.target.value)} readOnly={!canEdit} placeholder="例: 合格体験、英語" />
          </label>
          <label className="field">
            <span>出演者ラベル（「、」または「,」区切り）</span>
            <input value={performers} onChange={(e) => setPerformers(e.target.value)} readOnly={!canEdit} placeholder="例: 卒業生A、講師" />
            <span className="muted small">実名ではなく、役割や仮名のラベルを推奨します。</span>
          </label>
        </div>
        {!labelsValid && <p className="text-danger small">カテゴリ・出演者ラベルは1件あたり50文字以内で入力してください。</p>}
        <label className="field">
          <span>メモ</span>
          <textarea value={memo} onChange={(e) => setMemo(e.target.value)} maxLength={10000} rows={3} readOnly={!canEdit} />
        </label>

        <fieldset className="fieldset">
          <legend>許諾の記録</legend>
          <p className="muted small">
            それぞれ別の許諾として記録します。{isOwnerOrAdmin ? '' : '変更できるのは動画の所有者と管理者のみです。'}
          </p>
          <div className="form-grid">
            {CONSENT_FIELDS.map((field) => (
              <label key={field.key} className="field">
                <span>{field.label}</span>
                <select
                  value={consent[field.key]}
                  onChange={(e) => setConsent({ ...consent, [field.key]: e.target.value as Consent })}
                  disabled={!isOwnerOrAdmin}
                  data-testid={`consent-${field.key}`}
                >
                  {(Object.keys(CONSENT_LABELS) as Consent[]).map((value) => (
                    <option key={value} value={value}>
                      {CONSENT_LABELS[value]}
                    </option>
                  ))}
                </select>
                <span className="muted small">{field.help}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <ErrorNotice error={save.error} />
        {canEdit && (
          <div>
            <button type="submit" className="btn btn-primary" disabled={!changed || !valid || save.isPending} data-testid="save-metadata">
              {save.isPending ? '保存中…' : '動画情報を保存'}
            </button>
          </div>
        )}
      </form>

      <section>
        <h3>ファイル情報</h3>
        <dl className="meta-list small">
          <div>
            <dt>元ファイル名</dt>
            <dd>{video.original_filename}</dd>
          </div>
          <div>
            <dt>アップロード日時</dt>
            <dd>{formatJst(video.created_at)}</dd>
          </div>
          <div>
            <dt>尺・容量</dt>
            <dd>
              {formatDuration(video.duration_ms)}・{formatBytes(video.size_bytes)}
            </dd>
          </div>
          <div>
            <dt>映像</dt>
            <dd>
              {video.width && video.height ? `${video.width}×${video.height}` : '—'}・{video.video_codec ?? '—'}
              {video.rotation ? `・回転 ${video.rotation}°` : ''}・{video.container ?? '—'}
            </dd>
          </div>
          <div>
            <dt>音声</dt>
            <dd>{video.has_audio ? (video.audio_codec ?? 'あり') : 'なし'}</dd>
          </div>
          <div>
            <dt>SHA-256</dt>
            <dd className="mono break">{video.sha256}</dd>
          </div>
        </dl>
        <a className="btn btn-small" href={videoApi.downloadUrl(video.id)} download>
          元動画をダウンロード
        </a>
      </section>

      {isOwnerOrAdmin && <SharingSection video={video} />}
    </div>
  );
}

function SharingSection({ video }: { video: Video }) {
  const members = useQuery({ queryKey: keys.members(video.id), queryFn: () => videoApi.members(video.id) });
  const users = useQuery({ queryKey: keys.users, queryFn: userApi.directory });
  return (
    <section>
      <h3>共有（閲覧・編集を許可する利用者）</h3>
      <p className="muted small">
        編集者は自分の動画と、ここで共有された動画だけを利用できます。管理者はすべての動画を利用できます。
      </p>
      <ErrorNotice error={members.error ?? users.error} />
      {(members.isLoading || users.isLoading) && <Loading />}
      {members.data && users.data && (
        <SharingForm
          key={members.dataUpdatedAt}
          video={video}
          members={members.data}
          users={users.data.filter((u) => u.id !== video.owner_id)}
        />
      )}
    </section>
  );
}

function SharingForm({ video, members, users }: { video: Video; members: Member[]; users: User[] }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const initial: Record<string, Permission | ''> = {};
  for (const member of members) initial[member.user_id] = member.permission as Permission;
  const [permissions, setPermissions] = useState(initial);

  const save = useMutation({
    mutationFn: () =>
      videoApi.setMembers(
        video.id,
        Object.entries(permissions).flatMap(([user_id, permission]) => (permission ? [{ user_id, permission }] : [])),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.members(video.id), saved);
      toast.success('共有設定を保存しました。');
    },
  });

  const changed = users.some((u) => (permissions[u.id] ?? '') !== (initial[u.id] ?? ''));

  if (users.length === 0) return <p className="muted">共有できる利用者が他にいません（管理画面で利用者を追加できます）。</p>;

  return (
    <div className="stack">
      <div className="table-wrap">
        <table className="table" data-testid="members-table">
          <thead>
            <tr>
              <th>ログインID</th>
              <th>ロール</th>
              <th>この動画への権限</th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <td>{u.login_id}</td>
                <td>{u.role === 'ADMIN' ? '管理者（常に全件可）' : '編集者'}</td>
                <td>
                  <select
                    value={permissions[u.id] ?? ''}
                    onChange={(e) => setPermissions({ ...permissions, [u.id]: e.target.value as Permission | '' })}
                    aria-label={`${u.login_id} の権限`}
                  >
                    <option value="">共有しない</option>
                    <option value="VIEW">閲覧のみ</option>
                    <option value="EDIT">編集可</option>
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ErrorNotice error={save.error} />
      {users.length > 0 && !changed && save.isSuccess && <Notice kind="success">保存済みです。</Notice>}
      <div>
        <button type="button" className="btn btn-primary btn-small" onClick={() => save.mutate()} disabled={!changed || save.isPending} data-testid="save-members">
          {save.isPending ? '保存中…' : '共有設定を保存'}
        </button>
      </div>
    </div>
  );
}
