import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { useBlocker } from 'react-router-dom';
import { isApiError } from '../../api/errors';
import { transcriptApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Segment } from '../../api/types';
import { Badge, ErrorNotice, Loading, Notice } from '../../components/Feedback';
import { ConfirmDialog } from '../../components/Modal';
import { Tabs } from '../../components/Tabs';
import { useToast } from '../../components/toastContext';
import { SectionsEditor } from './SectionsEditor';
import { SegmentRow } from './SegmentRow';
import { DEFAULT_SPEAKER_LABELS, useCustomSpeakerLabels } from './speakerLabels';
import {
  effectiveNeedsReview,
  effectiveSpeaker,
  effectiveText,
  sectionsToDrafts,
  toSectionsPayload,
  toSegmentPatches,
  withNeedsReview,
  withoutSaved,
  withSpeaker,
  withText,
  type DraftMap,
  type SectionDraft,
} from './transcriptDraft';

interface TranscriptEditorProps {
  transcriptId: string;
  videoId: string;
  canEdit: boolean;
  currentMs: number;
  onSeek: (ms: number) => void;
  /** Hand the text of the checked segments to the AI image prompt (the user still reviews it there). */
  onUseForPrompt: (text: string) => void;
  onDirtyChange: (dirty: boolean) => void;
}

type EditorTab = 'segments' | 'sections';

export function TranscriptEditor({
  transcriptId,
  videoId,
  canEdit,
  currentMs,
  onSeek,
  onUseForPrompt,
  onDirtyChange,
}: TranscriptEditorProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  // The cached copy is the base of the user's edits: never refetch it behind their back, otherwise the
  // revision sent on save would no longer prove what the edits were made against.
  const query = useQuery({
    queryKey: keys.transcript(transcriptId),
    queryFn: () => transcriptApi.get(transcriptId),
    staleTime: Infinity,
    refetchOnMount: 'always',
  });
  const transcript = query.data;

  const [drafts, setDrafts] = useState<DraftMap>({});
  const [sectionsDraft, setSectionsDraft] = useState<SectionDraft[] | null>(null);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [tab, setTab] = useState<EditorTab>('segments');
  const [conflict, setConflict] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [newLabel, setNewLabel] = useState('');
  const { custom, add: addCustomLabel } = useCustomSpeakerLabels();
  const listRef = useRef<HTMLOListElement>(null);
  const sectionKey = useRef(1);

  const segments = useMemo(() => transcript?.segments ?? [], [transcript]);
  const dirty = Object.keys(drafts).length > 0 || sectionsDraft !== null;

  useEffect(() => {
    onDirtyChange(dirty);
    return () => onDirtyChange(false);
  }, [dirty, onDirtyChange]);

  // Leaving with unsaved edits: ask first (in-app navigation and tab close / reload).
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);

  const save = useMutation({
    mutationFn: (vars: { revision: number; drafts: DraftMap; sections: SectionDraft[] | null }) =>
      transcriptApi.patch(transcriptId, {
        revision: vars.revision,
        segments: toSegmentPatches(vars.drafts),
        ...(vars.sections ? { sections: toSectionsPayload(vars.sections) } : {}),
      }),
    onSuccess: (saved, vars) => {
      queryClient.setQueryData(keys.transcript(transcriptId), saved);
      setDrafts((current) => withoutSaved(current, vars.drafts));
      setSectionsDraft((current) => (current === vars.sections ? null : current));
      setConflict(false);
      void queryClient.invalidateQueries({ queryKey: keys.transcripts(videoId) });
      toast.success('文字起こしを保存しました。');
    },
    onError: (error) => {
      if (isApiError(error, 'REVISION_CONFLICT')) setConflict(true);
    },
  });

  const doSave = () => {
    if (!transcript || !dirty || save.isPending || conflict) return;
    save.mutate({ revision: transcript.revision, drafts, sections: sectionsDraft });
  };

  const reloadLatest = async () => {
    setDrafts({});
    setSectionsDraft(null);
    setConflict(false);
    save.reset();
    await query.refetch();
  };

  const onText = useCallback((segment: Segment, text: string | null) => {
    setDrafts((current) => withText(current, segment, text));
  }, []);
  const onSpeaker = useCallback((segment: Segment, label: string) => {
    setDrafts((current) => withSpeaker(current, segment, label));
  }, []);
  const onNeedsReview = useCallback((segment: Segment, value: boolean) => {
    setDrafts((current) => withNeedsReview(current, segment, value));
  }, []);
  const onToggleSelect = useCallback((segmentId: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(segmentId)) next.delete(segmentId);
      else next.add(segmentId);
      return next;
    });
  }, []);

  const speakerOptions = useMemo(() => {
    const labels = new Set<string>([...DEFAULT_SPEAKER_LABELS, ...custom]);
    for (const segment of segments) {
      if (segment.speaker_label) labels.add(segment.speaker_label);
    }
    return [...labels];
  }, [custom, segments]);

  const activeId = useMemo(() => {
    for (let i = segments.length - 1; i >= 0; i -= 1) {
      const segment = segments[i];
      if (segment && segment.start_ms <= currentMs) return currentMs < segment.end_ms ? segment.segment_id : null;
    }
    return null;
  }, [segments, currentMs]);

  // Keep the playing segment visible, unless the user is working inside the list (typing, choosing a speaker).
  useEffect(() => {
    const list = listRef.current;
    if (!autoScroll || !activeId || !list) return;
    if (list.contains(document.activeElement)) return;
    const row = list.querySelector<HTMLElement>(`[data-segment-id="${activeId}"]`);
    if (!row) return;
    const listBox = list.getBoundingClientRect();
    const rowBox = row.getBoundingClientRect();
    if (rowBox.top < listBox.top || rowBox.bottom > listBox.bottom) {
      list.scrollTop += rowBox.top - listBox.top - 8;
    }
  }, [activeId, autoScroll]);

  if (query.isLoading) return <Loading label="文字起こしを読み込み中…" />;
  if (query.error || !transcript) return <ErrorNotice error={query.error} />;

  const chosen = segments.filter((segment) => selected.has(segment.segment_id));
  const sections = sectionsDraft ?? sectionsToDrafts(transcript.sections);
  const reviewCount = segments.filter((segment) => effectiveNeedsReview(segment, drafts[segment.segment_id])).length;

  const createSection = (fromSelection: boolean) => {
    const source = fromSelection ? chosen : [];
    const isQuestion = (segment: Segment) => effectiveSpeaker(segment, drafts[segment.segment_id]).includes('質問');
    const text = (list: Segment[]) => list.map((segment) => effectiveText(segment, drafts[segment.segment_id])).join('\n');
    const section: SectionDraft = {
      key: `new-${sectionKey.current++}`,
      title: '',
      question: text(source.filter(isQuestion)),
      answer: text(source.filter((segment) => !isQuestion(segment))),
      source_segment_ids: source.map((segment) => segment.segment_id),
    };
    setSectionsDraft([...sections, section]);
    setTab('sections');
  };

  const applySpeakerToSelection = (label: string) => {
    setDrafts((current) => chosen.reduce((acc, segment) => withSpeaker(acc, segment, label), current));
  };

  const addLabel = () => {
    if (addCustomLabel(newLabel)) setNewLabel('');
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault();
      doSave();
    }
  };

  return (
    <div className="transcript-editor" onKeyDown={onKeyDown}>
      <div className="editor-savebar">
        <span className="small muted">
          リビジョン {transcript.revision}・{segments.length} セグメント
          {reviewCount > 0 && `・要確認 ${reviewCount} 件`}
        </span>
        {dirty ? (
          <Badge tone="danger">
            <span data-testid="unsaved-indicator">未保存の変更があります</span>
          </Badge>
        ) : (
          <span className="small text-success" data-testid="saved-indicator">
            すべて保存済み
          </span>
        )}
        {canEdit && (
          <button
            type="button"
            className="btn btn-primary"
            onClick={doSave}
            disabled={!dirty || save.isPending || conflict}
            data-testid="save-transcript"
            title="Ctrl+S でも保存できます"
          >
            {save.isPending ? '保存中…' : '保存'}
          </button>
        )}
      </div>

      {conflict && (
        <Notice kind="error" testId="conflict-notice">
          <p>
            <strong>保存できませんでした：</strong>
            他の利用者がこの文字起こしを更新しました。上書きを防ぐため、あなたの変更は保存されていません。
            必要な編集内容を控えてから最新の内容を読み込んでください。
          </p>
          <button type="button" className="btn btn-small" onClick={() => void reloadLatest()}>
            最新の内容を読み込む（未保存の変更は破棄されます）
          </button>
        </Notice>
      )}
      {!conflict && <ErrorNotice error={save.error} />}
      {!canEdit && <Notice>この動画は閲覧のみ許可されています（編集はできません）。</Notice>}

      <Tabs<EditorTab>
        label="文字起こしの表示切替"
        active={tab}
        onChange={setTab}
        tabs={[
          { id: 'segments', label: '文字起こし' },
          { id: 'sections', label: `質問・回答の整理（${sections.length}）` },
        ]}
      />

      {tab === 'segments' && (
        <>
          <div className="toolbar">
            <label className="check">
              <input type="checkbox" checked={autoScroll} onChange={(event) => setAutoScroll(event.target.checked)} />
              再生位置に自動スクロール
            </label>
            {canEdit && (
              <span className="inline-form">
                <input
                  value={newLabel}
                  onChange={(event) => setNewLabel(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') {
                      event.preventDefault();
                      addLabel();
                    }
                  }}
                  placeholder="話者ラベルを追加（例: 保護者）"
                  maxLength={50}
                  aria-label="追加する話者ラベル"
                  data-testid="new-speaker-label"
                />
                <button type="button" className="btn btn-small" onClick={addLabel} disabled={!newLabel.trim()}>
                  追加
                </button>
              </span>
            )}
          </div>
          {chosen.length > 0 && (
            <div className="toolbar toolbar-selection" data-testid="selection-toolbar">
              <strong className="small">{chosen.length} 件選択中</strong>
              {canEdit && (
                <select
                  value=""
                  onChange={(event) => {
                    if (event.target.value) applySpeakerToSelection(event.target.value === '__none__' ? '' : event.target.value);
                  }}
                  aria-label="選択中のセグメントに話者を設定"
                >
                  <option value="">話者をまとめて設定…</option>
                  <option value="__none__">（話者なし）</option>
                  {speakerOptions.map((label) => (
                    <option key={label} value={label}>
                      {label}
                    </option>
                  ))}
                </select>
              )}
              {canEdit && (
                <button type="button" className="btn btn-small" onClick={() => createSection(true)}>
                  Q&amp;Aセクションを作成
                </button>
              )}
              {canEdit && (
                <button
                  type="button"
                  className="btn btn-small"
                  onClick={() =>
                    onUseForPrompt(chosen.map((segment) => effectiveText(segment, drafts[segment.segment_id])).join('\n'))
                  }
                  title="選択した発言をAI画像生成の指示文欄に取り込みます（送信前に必ず内容を確認・匿名化してください）"
                >
                  AI画像の指示文に取り込む
                </button>
              )}
              <button type="button" className="btn btn-ghost btn-small" onClick={() => setSelected(new Set())}>
                選択解除
              </button>
            </div>
          )}
          {segments.length === 0 && <p className="muted">この版にはセグメントがありません。</p>}
          <ol className="segment-list" ref={listRef} data-testid="segment-list">
            {segments.map((segment) => (
              <SegmentRow
                key={segment.segment_id}
                segment={segment}
                draft={drafts[segment.segment_id]}
                active={segment.segment_id === activeId}
                selected={selected.has(segment.segment_id)}
                canEdit={canEdit}
                speakerOptions={speakerOptions}
                onSeek={onSeek}
                onText={onText}
                onSpeaker={onSpeaker}
                onNeedsReview={onNeedsReview}
                onToggleSelect={onToggleSelect}
              />
            ))}
          </ol>
        </>
      )}

      {tab === 'sections' && (
        <SectionsEditor
          sections={sections}
          segments={segments}
          selectedCount={chosen.length}
          canEdit={canEdit}
          onChange={setSectionsDraft}
          onCreateFromSelection={() => createSection(true)}
          onCreateEmpty={() => createSection(false)}
          onReplaceSources={(key) =>
            setSectionsDraft(
              sections.map((section) =>
                section.key === key
                  ? { ...section, source_segment_ids: chosen.map((segment) => segment.segment_id) }
                  : section,
              ),
            )
          }
          onSeek={onSeek}
        />
      )}

      {blocker.state === 'blocked' && (
        <ConfirmDialog
          title="未保存の変更があります"
          confirmLabel="保存せずに移動"
          danger
          onConfirm={() => blocker.proceed()}
          onCancel={() => blocker.reset()}
        >
          <p>このページを離れると、保存していない編集内容は失われます。</p>
        </ConfirmDialog>
      )}
    </div>
  );
}
