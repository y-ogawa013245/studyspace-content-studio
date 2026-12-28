import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { imageApi, jobApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Image, ImageFormat, ImageKind, ImagePatch, Preset, Selection, Video } from '../../api/types';
import { Badge, ErrorNotice, Loading, Notice } from '../../components/Feedback';
import { ConfirmDialog, Modal } from '../../components/Modal';
import { useToast } from '../../components/toastContext';
import { formatBytes, formatJst, formatPosition } from '../../lib/format';
import { AI_NOT_A_PHOTO_NOTE, IMAGE_KIND_LABELS, PRESET_LABELS, PRESETS, SELECTION_LABELS } from '../../lib/labels';

const KIND_TONES: Record<ImageKind, string> = { FRAME: 'frame', AI_GENERATED: 'ai', DERIVED: 'derived' };
const SELECTION_TONES: Record<Selection, string> = { CANDIDATE: 'neutral', SELECTED: 'success', REJECTED: 'danger' };

export function ImageBadges({ image }: { image: Image }) {
  const kind = image.kind as ImageKind;
  const selection = image.selection as Selection;
  return (
    <>
      <Badge tone={KIND_TONES[kind] ?? 'neutral'}>{IMAGE_KIND_LABELS[kind] ?? image.kind}</Badge>
      {image.is_ai_generated && kind !== 'AI_GENERATED' && (
        <Badge tone="ai" title={AI_NOT_A_PHOTO_NOTE}>
          元画像: AI生成
        </Badge>
      )}
      {image.auto_extracted && <Badge tone="neutral">自動候補</Badge>}
      <Badge tone={SELECTION_TONES[selection] ?? 'neutral'}>{SELECTION_LABELS[selection] ?? image.selection}</Badge>
    </>
  );
}

interface GalleryPanelProps {
  video: Video;
  transcriptId: string | null;
  onSeek: (ms: number) => void;
}

export function GalleryPanel({ video, transcriptId, onSeek }: GalleryPanelProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const canEdit = video.can_edit;
  const images = useQuery({ queryKey: keys.images(video.id), queryFn: () => imageApi.list(video.id) });
  const [kindFilter, setKindFilter] = useState<ImageKind | ''>('');
  const [selectionFilter, setSelectionFilter] = useState<Selection | ''>('');
  const [openId, setOpenId] = useState<string | null>(null);
  const [auto, setAuto] = useState({ open: false, interval: '', scene: true, useTranscript: true });

  const replaceInCache = (updated: Image) =>
    queryClient.setQueryData<Image[]>(keys.images(video.id), (current) =>
      current?.map((image) => (image.id === updated.id ? updated : image)),
    );

  const patch = useMutation({
    mutationFn: ({ id, body }: { id: string; body: ImagePatch }) => imageApi.patch(id, body),
    onSuccess: replaceInCache,
    onError: (error) => toast.error(error),
  });

  const autoExtract = useMutation({
    mutationFn: () =>
      jobApi.create(video.id, {
        type: 'EXTRACT_FRAMES',
        interval_seconds: auto.interval.trim() ? Number(auto.interval) : null,
        use_scene_detection: auto.scene,
        transcript_id: auto.useTranscript ? transcriptId : null,
      }),
    onSuccess: () => {
      toast.success('静止画の自動抽出を開始しました。');
      setAuto((current) => ({ ...current, open: false }));
      void queryClient.invalidateQueries({ queryKey: keys.jobs(video.id) });
    },
  });

  const all = images.data ?? [];
  const shown = all.filter(
    (image) => (!kindFilter || image.kind === kindFilter) && (!selectionFilter || image.selection === selectionFilter),
  );
  const opened = all.find((image) => image.id === openId) ?? null;
  const intervalValue = Number(auto.interval);
  const intervalValid = !auto.interval.trim() || (Number.isInteger(intervalValue) && intervalValue >= 1 && intervalValue <= 3600);

  return (
    <div className="stack">
      <div className="toolbar">
        <label className="inline-field">
          <span className="small">種別</span>
          <select value={kindFilter} onChange={(event) => setKindFilter(event.target.value as ImageKind | '')}>
            <option value="">すべて</option>
            {(Object.keys(IMAGE_KIND_LABELS) as ImageKind[]).map((kind) => (
              <option key={kind} value={kind}>
                {IMAGE_KIND_LABELS[kind]}
              </option>
            ))}
          </select>
        </label>
        <label className="inline-field">
          <span className="small">採用状態</span>
          <select value={selectionFilter} onChange={(event) => setSelectionFilter(event.target.value as Selection | '')}>
            <option value="">すべて</option>
            {(Object.keys(SELECTION_LABELS) as Selection[]).map((selection) => (
              <option key={selection} value={selection}>
                {SELECTION_LABELS[selection]}
              </option>
            ))}
          </select>
        </label>
        <span className="small muted">
          {shown.length} / {all.length} 枚（採用 {all.filter((image) => image.selection === 'SELECTED').length} 枚）
        </span>
        {canEdit && (
          <button
            type="button"
            className="btn btn-small"
            onClick={() => setAuto((current) => ({ ...current, open: true }))}
            data-testid="auto-extract"
          >
            静止画候補を自動抽出
          </button>
        )}
      </div>
      <p className="muted small">
        「現在位置から静止画を抽出」は動画プレイヤーの下にあります。
        <span className="legend">
          <Badge tone="frame">動画フレーム</Badge>＝元動画から切り出した画像 ／ 
          <Badge tone="ai">AI生成</Badge>＝AIが作成したイメージ画像（実際の撮影写真ではありません） ／ 
          <Badge tone="derived">加工版</Badge>＝トリミング・リサイズした派生画像
        </span>
      </p>

      <ErrorNotice error={images.error} />
      {images.isLoading && <Loading />}
      {images.data && all.length === 0 && <p className="muted">画像はまだありません。</p>}

      <ul className="image-grid" data-testid="image-grid">
        {shown.map((image) => (
          <li
            key={image.id}
            className={`image-card image-card-${image.selection.toLowerCase()}${image.is_ai_generated ? ' image-card-ai' : ''}`}
            data-testid="image-card"
            data-kind={image.kind}
            data-selection={image.selection}
          >
            <button
              type="button"
              className="image-thumb"
              onClick={() => setOpenId(image.id)}
              aria-label="画像を拡大して詳細を表示"
            >
              <img src={imageApi.inlineUrl(image.id)} alt={image.alt_text} loading="lazy" />
              {image.is_ai_generated && <span className="ai-ribbon">AI生成・実写ではありません</span>}
            </button>
            <div className="image-card-body">
              <div className="badges">
                <ImageBadges image={image} />
              </div>
              <div className="small muted">
                {image.timestamp_ms !== null ? (
                  <button
                    type="button"
                    className="link"
                    onClick={() => onSeek(image.timestamp_ms ?? 0)}
                    title="この位置へ動画を移動"
                  >
                    {formatPosition(image.timestamp_ms)}
                  </button>
                ) : (
                  <span>時刻なし</span>
                )}
                ・{image.width}×{image.height}・{image.format}
              </div>
              <div className="image-actions">
                {canEdit && (
                  <>
                    <button
                      type="button"
                      className={`btn btn-small${image.selection === 'SELECTED' ? ' btn-success' : ''}`}
                      aria-pressed={image.selection === 'SELECTED'}
                      onClick={() =>
                        patch.mutate({
                          id: image.id,
                          body: { selection: image.selection === 'SELECTED' ? 'CANDIDATE' : 'SELECTED' },
                        })
                      }
                      data-testid="image-select"
                    >
                      採用
                    </button>
                    <button
                      type="button"
                      className={`btn btn-small${image.selection === 'REJECTED' ? ' btn-danger' : ''}`}
                      aria-pressed={image.selection === 'REJECTED'}
                      onClick={() =>
                        patch.mutate({
                          id: image.id,
                          body: { selection: image.selection === 'REJECTED' ? 'CANDIDATE' : 'REJECTED' },
                        })
                      }
                      data-testid="image-reject"
                    >
                      不採用
                    </button>
                  </>
                )}
                <button type="button" className="btn btn-small" onClick={() => setOpenId(image.id)}>
                  拡大・詳細
                </button>
                <a className="btn btn-small" href={imageApi.downloadUrl(image.id)} download>
                  DL
                </a>
              </div>
            </div>
          </li>
        ))}
      </ul>

      {opened && (
        <ImageDetail
          key={opened.id}
          image={opened}
          canEdit={canEdit}
          videoId={video.id}
          onClose={() => setOpenId(null)}
          onOpenImage={setOpenId}
          onUpdated={replaceInCache}
        />
      )}

      {auto.open && (
        <ConfirmDialog
          title="静止画候補の自動抽出"
          confirmLabel="抽出を開始"
          busy={autoExtract.isPending}
          confirmDisabled={!intervalValid}
          onConfirm={() => autoExtract.mutate()}
          onCancel={() => setAuto((current) => ({ ...current, open: false }))}
        >
          <p>
            一定間隔・場面変化・発言の代表位置から候補を抽出します。ブレや暗すぎるフレーム、よく似たフレームは自動的に除外されます。
          </p>
          <ErrorNotice error={autoExtract.error} />
          <label className="field">
            <span>抽出間隔（秒）※空欄なら管理設定の既定値</span>
            <input
              type="number"
              min={1}
              max={3600}
              value={auto.interval}
              onChange={(event) => setAuto({ ...auto, interval: event.target.value })}
            />
          </label>
          <label className="check">
            <input type="checkbox" checked={auto.scene} onChange={(event) => setAuto({ ...auto, scene: event.target.checked })} />
            場面変化の検出も使う
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={auto.useTranscript && transcriptId !== null}
              disabled={transcriptId === null}
              onChange={(event) => setAuto({ ...auto, useTranscript: event.target.checked })}
            />
            表示中の文字起こしのセグメント位置も候補にする
          </label>
        </ConfirmDialog>
      )}
    </div>
  );
}

interface ImageDetailProps {
  image: Image;
  canEdit: boolean;
  videoId: string;
  onClose: () => void;
  onOpenImage: (id: string) => void;
  onUpdated: (image: Image) => void;
}

function ImageDetail({ image, canEdit, videoId, onClose, onOpenImage, onUpdated }: ImageDetailProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [altText, setAltText] = useState(image.alt_text);
  const [memo, setMemo] = useState(image.memo);
  const [preset, setPreset] = useState<Preset | ''>('wide_16_9');
  const [format, setFormat] = useState<ImageFormat>('JPEG');
  const [maxWidth, setMaxWidth] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);

  const save = useMutation({
    mutationFn: (body: ImagePatch) => imageApi.patch(image.id, body),
    onSuccess: (updated) => {
      onUpdated(updated);
      toast.success('画像の情報を保存しました。');
    },
  });

  const derive = useMutation({
    mutationFn: () =>
      imageApi.derive(image.id, {
        preset: preset || null,
        max_width: maxWidth.trim() ? Number(maxWidth) : null,
        format,
      }),
    onSuccess: (created) => {
      toast.success('加工版を作成しました（元の画像は変更されません）。');
      void queryClient.invalidateQueries({ queryKey: keys.images(videoId) });
      void queryClient.invalidateQueries({ queryKey: keys.video(videoId) });
      onOpenImage(created.id);
    },
  });

  const remove = useMutation({
    mutationFn: () => imageApi.remove(image.id),
    onSuccess: () => {
      toast.success('画像の削除を受け付けました。');
      void queryClient.invalidateQueries({ queryKey: keys.images(videoId) });
      void queryClient.invalidateQueries({ queryKey: keys.jobs(videoId) });
      onClose();
    },
  });

  const widthValue = Number(maxWidth);
  const widthValid = !maxWidth.trim() || (Number.isInteger(widthValue) && widthValue >= 16 && widthValue <= 8000);
  const dirty = altText !== image.alt_text || memo !== image.memo;

  return (
    <Modal title="画像の詳細" onClose={onClose} wide>
      <div className="lightbox" data-testid="image-detail">
        <div className="lightbox-image">
          <img src={imageApi.inlineUrl(image.id)} alt={image.alt_text} />
        </div>
        <div className="lightbox-side stack">
          <div className="badges">
            <ImageBadges image={image} />
          </div>
          {image.is_ai_generated && (
            <Notice kind="warn" testId="ai-image-note">
              {AI_NOT_A_PHOTO_NOTE}
            </Notice>
          )}
          <dl className="meta-list small">
            <div>
              <dt>出典</dt>
              <dd>
                {image.origin_kind === 'AI_GENERATED'
                  ? `AI生成（${image.provider ?? '提供元不明'}${image.model ? ` / ${image.model}` : ''}）`
                  : '元動画のフレーム'}
                {image.parent_image_id && (
                  <>
                    ・
                    <button type="button" className="link" onClick={() => onOpenImage(image.parent_image_id ?? image.id)}>
                      元の画像を表示
                    </button>
                  </>
                )}
              </dd>
            </div>
            {image.timestamp_ms !== null && (
              <div>
                <dt>抽出時刻</dt>
                <dd>{formatPosition(image.timestamp_ms)}</dd>
              </div>
            )}
            <div>
              <dt>作成日時</dt>
              <dd>{formatJst(image.created_at)}</dd>
            </div>
            <div>
              <dt>寸法・形式</dt>
              <dd>
                {image.width}×{image.height}・{image.format}・{formatBytes(image.size_bytes)}
              </dd>
            </div>
            {image.prompt && (
              <div>
                <dt>指示文</dt>
                <dd className="prewrap">{image.prompt}</dd>
              </div>
            )}
          </dl>

          <label className="field">
            <span>代替テキスト候補</span>
            <textarea
              value={altText}
              onChange={(event) => setAltText(event.target.value)}
              maxLength={500}
              rows={2}
              readOnly={!canEdit}
              data-testid="image-alt"
            />
          </label>
          <label className="field">
            <span>メモ</span>
            <textarea
              value={memo}
              onChange={(event) => setMemo(event.target.value)}
              maxLength={2000}
              rows={2}
              readOnly={!canEdit}
            />
          </label>
          <ErrorNotice error={save.error} />
          <div className="toolbar">
            {canEdit && (
              <button
                type="button"
                className="btn btn-primary btn-small"
                onClick={() => save.mutate({ alt_text: altText, memo })}
                disabled={!dirty || save.isPending}
              >
                {save.isPending ? '保存中…' : '代替テキスト・メモを保存'}
              </button>
            )}
            <a className="btn btn-small" href={imageApi.downloadUrl(image.id)} download>
              ダウンロード
            </a>
          </div>

          {canEdit && (
            <fieldset className="fieldset">
              <legend>加工版を作成（トリミング・リサイズ）</legend>
              <p className="muted small">元の画像はそのまま残り、中央基準で切り抜いた新しい画像（加工版）が追加されます。縦横比を引き伸ばすことはありません。</p>
              <div className="form-row">
                <label className="field">
                  <span>切り抜き</span>
                  <select value={preset} onChange={(event) => setPreset(event.target.value as Preset | '')}>
                    <option value="">切り抜かない</option>
                    {PRESETS.map((value) => (
                      <option key={value} value={value}>
                        {PRESET_LABELS[value]}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>最大幅(px)</span>
                  <input
                    type="number"
                    min={16}
                    max={8000}
                    value={maxWidth}
                    onChange={(event) => setMaxWidth(event.target.value)}
                    placeholder="指定なし"
                  />
                </label>
                <label className="field">
                  <span>形式</span>
                  <select value={format} onChange={(event) => setFormat(event.target.value as ImageFormat)}>
                    <option value="JPEG">JPEG</option>
                    <option value="PNG">PNG</option>
                    <option value="WEBP">WebP</option>
                  </select>
                </label>
              </div>
              <ErrorNotice error={derive.error} />
              <button
                type="button"
                className="btn btn-small"
                onClick={() => derive.mutate()}
                disabled={derive.isPending || !widthValid}
                data-testid="derive-image"
              >
                {derive.isPending ? '作成中…' : '加工版を作成'}
              </button>
            </fieldset>
          )}

          {canEdit && (
            <button type="button" className="btn btn-small btn-danger-outline" onClick={() => setConfirmDelete(true)}>
              この画像を削除
            </button>
          )}
        </div>
      </div>

      {confirmDelete && (
        <ConfirmDialog
          title="画像を削除"
          confirmLabel="削除する"
          danger
          busy={remove.isPending}
          onConfirm={() => remove.mutate()}
          onCancel={() => setConfirmDelete(false)}
        >
          <p>この画像1枚を削除します（元に戻せません）。動画・文字起こし・他の画像は削除されません。</p>
          <ErrorNotice error={remove.error} />
        </ConfirmDialog>
      )}
    </Modal>
  );
}
