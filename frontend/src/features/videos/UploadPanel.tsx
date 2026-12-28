import { useQueryClient } from '@tanstack/react-query';
import { useRef, useState, type DragEvent } from 'react';
import { ApiError } from '../../api/client';
import { errorMessage } from '../../api/errors';
import { keys } from '../../api/keys';
import { uploadVideo } from '../../api/upload';
import { formatBytes } from '../../lib/format';

interface UploadItem {
  id: number;
  name: string;
  size: number;
  loaded: number;
  status: 'uploading' | 'done' | 'error' | 'cancelled';
  message?: string;
  videoId?: string;
}

const ACCEPT = '.mp4,.mov,.webm,video/mp4,video/quicktime,video/webm';

export function UploadPanel() {
  const queryClient = useQueryClient();
  const [items, setItems] = useState<UploadItem[]>([]);
  const [title, setTitle] = useState('');
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const aborts = useRef(new Map<number, () => void>());
  const nextId = useRef(1);

  const update = (id: number, patch: Partial<UploadItem>) =>
    setItems((current) => current.map((item) => (item.id === id ? { ...item, ...patch } : item)));

  const start = (files: File[]) => {
    // A title only makes sense for a single file; several files fall back to their file names.
    const useTitle = files.length === 1 && title.trim() ? title.trim() : undefined;
    for (const file of files) {
      const id = nextId.current++;
      setItems((current) => [...current, { id, name: file.name, size: file.size, loaded: 0, status: 'uploading' }]);
      const handle = uploadVideo(file, useTitle, (loaded) => update(id, { loaded }));
      aborts.current.set(id, handle.abort);
      handle.promise
        .then((video) => {
          update(id, { status: 'done', loaded: file.size, videoId: video.id });
          void queryClient.invalidateQueries({ queryKey: keys.videos() });
          void queryClient.invalidateQueries({ queryKey: keys.admin.storage });
        })
        .catch((error: unknown) => {
          if (error instanceof ApiError && error.code === 'UPLOAD_CANCELLED') {
            update(id, { status: 'cancelled' });
          } else {
            update(id, { status: 'error', message: errorMessage(error) });
          }
        })
        .finally(() => aborts.current.delete(id));
    }
    setTitle('');
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    const files = [...event.dataTransfer.files];
    if (files.length > 0) start(files);
  };

  return (
    <section className="card" aria-labelledby="upload-heading">
      <h2 id="upload-heading">動画をアップロード</h2>
      <div
        className={`dropzone${dragging ? ' dropzone-active' : ''}`}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        data-testid="dropzone"
      >
        <p>ここに動画ファイルをドラッグ＆ドロップ、または</p>
        <button type="button" className="btn btn-primary" onClick={() => inputRef.current?.click()}>
          ファイルを選択
        </button>
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          multiple
          hidden
          data-testid="upload-input"
          onChange={(event) => {
            const files = [...(event.target.files ?? [])];
            event.target.value = '';
            if (files.length > 0) start(files);
          }}
        />
        <p className="muted small">対応形式: MP4 / MOV / WebM。アップロードした素材は非公開で保存されます。</p>
      </div>
      <label className="field">
        <span>タイトル（任意・1ファイルのときのみ適用。空欄ならファイル名）</span>
        <input value={title} onChange={(event) => setTitle(event.target.value)} maxLength={200} />
      </label>

      {items.length > 0 && (
        <ul className="upload-list" aria-label="アップロード状況">
          {items.map((item) => {
            const percent = item.size > 0 ? Math.min(100, Math.round((item.loaded / item.size) * 100)) : 0;
            const sent = item.loaded >= item.size;
            return (
              <li key={item.id} className="upload-item" data-status={item.status}>
                <div className="upload-item-head">
                  <span className="ellipsis">{item.name}</span>
                  <span className="muted small">{formatBytes(item.size)}</span>
                </div>
                {item.status === 'uploading' && (
                  <div className="upload-item-row">
                    {sent ? (
                      <>
                        <progress aria-label="サーバーで検査中" />
                        <span className="small">サーバーで検査中…</span>
                      </>
                    ) : (
                      <>
                        <progress value={percent} max={100} aria-label="アップロード進捗" />
                        <span className="small">{percent}%</span>
                      </>
                    )}
                    <button type="button" className="btn btn-small" onClick={() => aborts.current.get(item.id)?.()}>
                      中止
                    </button>
                  </div>
                )}
                {item.status === 'done' && <span className="text-success small">アップロード完了</span>}
                {item.status === 'cancelled' && <span className="muted small">中止しました</span>}
                {item.status === 'error' && (
                  <span className="text-danger small" role="alert">
                    {item.message}
                  </span>
                )}
                {item.status !== 'uploading' && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-small"
                    onClick={() => setItems((current) => current.filter((other) => other.id !== item.id))}
                  >
                    表示を消す
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
