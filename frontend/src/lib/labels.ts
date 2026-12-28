import type { Consent, ImageKind, JobStatus, Preset, ProcessingState, Selection } from '../api/types';

export const JOB_TYPE_LABELS: Record<string, string> = {
  TRANSCRIBE: '文字起こし',
  PROXY_VIDEO: '再生用動画の準備',
  EXTRACT_FRAMES: '静止画の自動抽出',
  EXTRACT_FRAME: '静止画の抽出（指定位置）',
  GENERATE_IMAGE: 'AI画像生成',
  FORMAT_TRANSCRIPT: '文字起こしの整形',
  EXPORT_ZIP: 'ZIP作成',
  DELETE_VIDEO: '動画の削除',
  DELETE_ASSET: '成果物の削除',
};

export const JOB_STATUS_LABELS: Record<JobStatus, string> = {
  WAITING: '待機中',
  RUNNING: '実行中',
  COMPLETED: '完了',
  FAILED: '失敗',
  CANCEL_REQUESTED: 'キャンセル処理中',
  CANCELLED: 'キャンセル済み',
};

export const ACTIVE_JOB_STATUSES: readonly string[] = ['WAITING', 'RUNNING', 'CANCEL_REQUESTED'];

export function isActiveJob(status: string): boolean {
  return ACTIVE_JOB_STATUSES.includes(status);
}

export const PROCESSING_STATE_LABELS: Record<ProcessingState, string> = {
  IDLE: '待機（処理なし）',
  PROCESSING: '処理中',
  FAILED: '失敗あり',
};

export const IMAGE_KIND_LABELS: Record<ImageKind, string> = {
  FRAME: '動画フレーム',
  AI_GENERATED: 'AI生成',
  DERIVED: '加工版',
};

export const SELECTION_LABELS: Record<Selection, string> = {
  CANDIDATE: '候補',
  SELECTED: '採用',
  REJECTED: '不採用',
};

export const CONSENT_LABELS: Record<Consent, string> = {
  UNKNOWN: '未確認',
  GRANTED: '許可あり',
  DENIED: '許可なし',
};

export const PRESET_LABELS: Record<Preset, string> = {
  wide_16_9: '横長 16:9',
  ogp_1200x630: 'OGP 1200×630',
  square_1_1: '正方形 1:1',
};

export const PRESETS: readonly Preset[] = ['wide_16_9', 'ogp_1200x630', 'square_1_1'];

export const AI_DISABLED_REASONS: Record<string, string> = {
  DISABLED_BY_ENVIRONMENT:
    'サーバーの環境設定で無効化されています（外部APIの選定・費用・個人情報の取り扱いの承認後に有効化されます）。',
  DISABLED_BY_ADMIN: '管理画面の設定で無効になっています。利用するには管理者が有効化する必要があります。',
  PROVIDER_NOT_SELECTED: '画像生成サービスが選定・設定されていません。',
};

export const AI_NOT_A_PHOTO_NOTE = 'AI生成画像です。実際のインタビュー場面を撮影した写真ではありません。';
