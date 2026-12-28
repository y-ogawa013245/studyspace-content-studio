import type { Section, SectionIn, Segment, SegmentPatch } from '../../api/types';

/** Unsaved changes to one segment. A missing key means "unchanged". */
export interface SegmentDraft {
  /** string = edited text, null = revert to the recognised text (unedited). */
  edited_text?: string | null;
  /** '' = no speaker */
  speaker_label?: string;
  needs_review?: boolean;
}

export type DraftMap = Record<string, SegmentDraft>;

export interface SectionDraft extends SectionIn {
  /** client-side list key (server section ids change on every save) */
  key: string;
}

export function sectionsToDrafts(sections: Section[]): SectionDraft[] {
  return sections.map((s) => ({
    key: s.section_id,
    title: s.title,
    question: s.question,
    answer: s.answer,
    source_segment_ids: s.source_segment_ids,
  }));
}

export function effectiveText(segment: Segment, draft: SegmentDraft | undefined): string {
  if (draft && draft.edited_text !== undefined) return draft.edited_text ?? segment.raw_text;
  return segment.edited_text ?? segment.raw_text;
}

export function isEdited(segment: Segment, draft: SegmentDraft | undefined): boolean {
  if (draft && draft.edited_text !== undefined) return draft.edited_text !== null;
  return segment.edited_text !== null;
}

export function effectiveSpeaker(segment: Segment, draft: SegmentDraft | undefined): string {
  return draft?.speaker_label ?? segment.speaker_label ?? '';
}

export function effectiveNeedsReview(segment: Segment, draft: SegmentDraft | undefined): boolean {
  return draft?.needs_review ?? segment.needs_review;
}

function prune(drafts: DraftMap, id: string, next: SegmentDraft): DraftMap {
  const copy = { ...drafts };
  if (Object.keys(next).length === 0) delete copy[id];
  else copy[id] = next;
  return copy;
}

/** Apply a text change; a value equal to what the server already has removes the draft entry. */
export function withText(drafts: DraftMap, segment: Segment, text: string | null): DraftMap {
  const next: SegmentDraft = { ...drafts[segment.segment_id] };
  const unchanged =
    text === null
      ? segment.edited_text === null
      : segment.edited_text === null
        ? text === segment.raw_text
        : text === segment.edited_text;
  if (unchanged) delete next.edited_text;
  else next.edited_text = text;
  return prune(drafts, segment.segment_id, next);
}

export function withSpeaker(drafts: DraftMap, segment: Segment, label: string): DraftMap {
  const next: SegmentDraft = { ...drafts[segment.segment_id] };
  if (label === (segment.speaker_label ?? '')) delete next.speaker_label;
  else next.speaker_label = label;
  return prune(drafts, segment.segment_id, next);
}

export function withNeedsReview(drafts: DraftMap, segment: Segment, value: boolean): DraftMap {
  const next: SegmentDraft = { ...drafts[segment.segment_id] };
  if (value === segment.needs_review) delete next.needs_review;
  else next.needs_review = value;
  return prune(drafts, segment.segment_id, next);
}

export function toSegmentPatches(drafts: DraftMap): SegmentPatch[] {
  return Object.entries(drafts).map(([segment_id, draft]) => {
    const patch: SegmentPatch = { segment_id };
    if (draft.edited_text !== undefined) patch.edited_text = draft.edited_text;
    if (draft.speaker_label !== undefined) patch.speaker_label = draft.speaker_label || null;
    if (draft.needs_review !== undefined) patch.needs_review = draft.needs_review;
    return patch;
  });
}

/** After a successful save, drop exactly what was sent; edits typed while the request was in flight stay. */
export function withoutSaved(current: DraftMap, sent: DraftMap): DraftMap {
  const result: DraftMap = {};
  for (const [id, draft] of Object.entries(current)) {
    const saved = sent[id];
    const rest: SegmentDraft = { ...draft };
    if (saved) {
      if (rest.edited_text === saved.edited_text) delete rest.edited_text;
      if (rest.speaker_label === saved.speaker_label) delete rest.speaker_label;
      if (rest.needs_review === saved.needs_review) delete rest.needs_review;
    }
    if (Object.keys(rest).length > 0) result[id] = rest;
  }
  return result;
}

export function toSectionsPayload(sections: SectionDraft[]): SectionIn[] {
  return sections.map(({ title, question, answer, source_segment_ids }) => ({
    title,
    question,
    answer,
    source_segment_ids,
  }));
}
