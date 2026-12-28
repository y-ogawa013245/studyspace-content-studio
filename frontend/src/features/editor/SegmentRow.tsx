import { memo } from 'react';
import type { Segment } from '../../api/types';
import { Badge } from '../../components/Feedback';
import { formatDuration } from '../../lib/format';
import {
  effectiveNeedsReview,
  effectiveSpeaker,
  effectiveText,
  isEdited,
  type SegmentDraft,
} from './transcriptDraft';

interface SegmentRowProps {
  segment: Segment;
  draft: SegmentDraft | undefined;
  active: boolean;
  selected: boolean;
  canEdit: boolean;
  speakerOptions: string[];
  onSeek: (ms: number) => void;
  onText: (segment: Segment, text: string | null) => void;
  onSpeaker: (segment: Segment, label: string) => void;
  onNeedsReview: (segment: Segment, value: boolean) => void;
  onToggleSelect: (segmentId: string) => void;
}

/** One transcript segment. Memoised: playback updates the position several times a second. */
export const SegmentRow = memo(function SegmentRow({
  segment,
  draft,
  active,
  selected,
  canEdit,
  speakerOptions,
  onSeek,
  onText,
  onSpeaker,
  onNeedsReview,
  onToggleSelect,
}: SegmentRowProps) {
  const text = effectiveText(segment, draft);
  const speaker = effectiveSpeaker(segment, draft);
  const needsReview = effectiveNeedsReview(segment, draft);
  const edited = isEdited(segment, draft);
  const options = speaker && !speakerOptions.includes(speaker) ? [...speakerOptions, speaker] : speakerOptions;
  const range = `${formatDuration(segment.start_ms)}–${formatDuration(segment.end_ms)}`;

  return (
    <li
      className={`segment${active ? ' segment-active' : ''}${needsReview ? ' segment-review' : ''}${
        draft ? ' segment-dirty' : ''
      }`}
      data-segment-id={segment.segment_id}
      data-testid="segment-row"
      data-active={active ? 'true' : undefined}
      aria-current={active ? 'true' : undefined}
    >
      <div className="segment-head">
        <input
          type="checkbox"
          checked={selected}
          onChange={() => onToggleSelect(segment.segment_id)}
          aria-label={`${range} のセグメントを選択`}
          data-testid="segment-select"
        />
        <button
          type="button"
          className="btn btn-small segment-time"
          onClick={() => onSeek(segment.start_ms)}
          title="この位置へ動画を移動"
          data-testid="segment-seek"
        >
          {range}
        </button>
        <select
          value={speaker}
          onChange={(event) => onSpeaker(segment, event.target.value)}
          disabled={!canEdit}
          aria-label="話者ラベル"
          data-testid="segment-speaker"
        >
          <option value="">（話者なし）</option>
          {options.map((label) => (
            <option key={label} value={label}>
              {label}
            </option>
          ))}
        </select>
        <label className="check">
          <input
            type="checkbox"
            checked={needsReview}
            onChange={(event) => onNeedsReview(segment, event.target.checked)}
            disabled={!canEdit}
          />
          要確認
        </label>
        {needsReview && <Badge tone="warn">要確認</Badge>}
        {edited && <Badge tone="info">編集済み</Badge>}
        {draft && <Badge tone="danger">未保存</Badge>}
        {edited && canEdit && (
          <button
            type="button"
            className="btn btn-ghost btn-small"
            onClick={() => onText(segment, null)}
            title="編集内容を破棄し、認識された原文に戻します"
          >
            原文に戻す
          </button>
        )}
      </div>
      <textarea
        className="segment-text"
        value={text}
        onChange={(event) => onText(segment, event.target.value)}
        readOnly={!canEdit}
        maxLength={20000}
        rows={Math.max(2, Math.ceil(text.length / 28))}
        aria-label={`${range} の発言`}
        data-testid="segment-text"
      />
      {edited && (
        <details className="segment-raw small">
          <summary>認識原文を表示</summary>
          <p>{segment.raw_text}</p>
        </details>
      )}
    </li>
  );
});
