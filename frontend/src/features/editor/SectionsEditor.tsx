import type { Segment } from '../../api/types';
import { formatDuration } from '../../lib/format';
import type { SectionDraft } from './transcriptDraft';

interface SectionsEditorProps {
  sections: SectionDraft[];
  segments: Segment[];
  selectedCount: number;
  canEdit: boolean;
  onChange: (sections: SectionDraft[]) => void;
  onCreateFromSelection: () => void;
  onCreateEmpty: () => void;
  onReplaceSources: (key: string) => void;
  onSeek: (ms: number) => void;
}

/** Manual question / answer organiser. Every section keeps the ids of the segments it was built from. */
export function SectionsEditor({
  sections,
  segments,
  selectedCount,
  canEdit,
  onChange,
  onCreateFromSelection,
  onCreateEmpty,
  onReplaceSources,
  onSeek,
}: SectionsEditorProps) {
  const byId = new Map(segments.map((segment) => [segment.segment_id, segment]));

  const patch = (key: string, change: Partial<SectionDraft>) =>
    onChange(sections.map((section) => (section.key === key ? { ...section, ...change } : section)));

  const move = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= sections.length) return;
    const next = [...sections];
    const [item] = next.splice(index, 1);
    if (!item) return;
    next.splice(target, 0, item);
    onChange(next);
  };

  return (
    <div className="sections">
      <p className="muted small">
        「文字起こし」タブでセグメントにチェックを入れてからセクションを作成すると、話者が「質問者」の発言は質問欄に、
        それ以外は回答欄に入ります。内容は自由に編集できますが、発言していない内容は書き足さないでください。
        元になったセグメントとの対応は保存されます。
      </p>
      {canEdit && (
        <div className="toolbar">
          <button
            type="button"
            className="btn btn-primary btn-small"
            onClick={onCreateFromSelection}
            disabled={selectedCount === 0}
            data-testid="section-from-selection"
          >
            選択中の {selectedCount} セグメントからセクションを作成
          </button>
          <button type="button" className="btn btn-small" onClick={onCreateEmpty}>
            空のセクションを追加
          </button>
        </div>
      )}
      {sections.length === 0 && <p className="muted">セクションはまだありません。</p>}
      <ol className="section-list">
        {sections.map((section, index) => {
          const sources = section.source_segment_ids
            .map((id) => byId.get(id))
            .filter((segment): segment is Segment => segment !== undefined)
            .sort((a, b) => a.start_ms - b.start_ms);
          const first = sources[0];
          const last = sources[sources.length - 1];
          return (
            <li key={section.key} className="section-item" data-testid="section-item">
              <div className="section-head">
                <strong>セクション {index + 1}</strong>
                {first && last ? (
                  <button
                    type="button"
                    className="btn btn-ghost btn-small"
                    onClick={() => onSeek(first.start_ms)}
                    title="出典の先頭へ動画を移動"
                  >
                    出典: {formatDuration(first.start_ms)}–{formatDuration(last.end_ms)}（{sources.length}セグメント）
                  </button>
                ) : (
                  <span className="muted small">出典セグメントなし</span>
                )}
                {canEdit && (
                  <span className="section-actions">
                    <button
                      type="button"
                      className="btn btn-small"
                      onClick={() => move(index, -1)}
                      disabled={index === 0}
                      aria-label="上へ移動"
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      className="btn btn-small"
                      onClick={() => move(index, 1)}
                      disabled={index === sections.length - 1}
                      aria-label="下へ移動"
                    >
                      ↓
                    </button>
                    <button
                      type="button"
                      className="btn btn-small"
                      onClick={() => onReplaceSources(section.key)}
                      disabled={selectedCount === 0}
                      title="出典を、現在チェックしているセグメントに置き換えます（本文は変わりません）"
                    >
                      出典を選択中に置換
                    </button>
                    <button
                      type="button"
                      className="btn btn-small btn-danger-outline"
                      onClick={() => onChange(sections.filter((other) => other.key !== section.key))}
                    >
                      削除
                    </button>
                  </span>
                )}
              </div>
              <label className="field">
                <span>見出し</span>
                <input
                  value={section.title}
                  onChange={(event) => patch(section.key, { title: event.target.value })}
                  readOnly={!canEdit}
                  maxLength={200}
                  data-testid="section-title"
                />
              </label>
              <label className="field">
                <span>質問</span>
                <textarea
                  value={section.question}
                  onChange={(event) => patch(section.key, { question: event.target.value })}
                  readOnly={!canEdit}
                  maxLength={20000}
                  rows={2}
                />
              </label>
              <label className="field">
                <span>回答</span>
                <textarea
                  value={section.answer}
                  onChange={(event) => patch(section.key, { answer: event.target.value })}
                  readOnly={!canEdit}
                  maxLength={50000}
                  rows={4}
                />
              </label>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
