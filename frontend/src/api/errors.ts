import { ApiError } from './client';

const MESSAGES: Record<string, string> = {
  NETWORK_ERROR: 'サーバーに接続できませんでした。通信状況を確認してもう一度お試しください。',
  UNAUTHENTICATED: 'ログインの有効期限が切れました。もう一度ログインしてください。',
  INVALID_CREDENTIALS: 'ログインIDまたはパスワードが正しくありません。',
  LOGIN_LOCKED: 'ログインの失敗が続いたため、一時的にロックされています。しばらく待ってからお試しください。',
  CSRF_FAILED: 'セッション情報が古くなっています。ページを再読み込みしてからやり直してください。',
  FORBIDDEN: 'この操作を行う権限がありません。',
  NOT_FOUND: '対象が見つかりません。削除されたか、閲覧権限がない可能性があります。',
  VALIDATION_ERROR: '入力内容に誤りがあります。',
  REVISION_CONFLICT: '他の利用者がこの文字起こしを更新しました。最新の内容を読み込んでから編集し直してください。',
  NO_AUDIO_TRACK: 'この動画には音声トラックがないため、文字起こしはできません（静止画の抽出のみ利用できます）。',
  FILE_TOO_LARGE: 'ファイルサイズが上限を超えています。',
  PAYLOAD_TOO_LARGE: '送信データが大きすぎます。',
  UNSUPPORTED_MEDIA: '対応していない動画ファイルです（MP4 / MOV / WebM に対応しています）。',
  UNSUPPORTED_FORMAT: '対応していないファイル形式です（MP4 / MOV / WebM に対応しています）。',
  NO_VIDEO_STREAM: 'このファイルには映像が含まれていません。動画ファイルを選択してください。',
  DURATION_LIMIT_EXCEEDED: '動画の長さが上限を超えています。',
  INSUFFICIENT_STORAGE: 'サーバーの空き容量が不足しています。管理者に連絡してください。',
  STORAGE_QUOTA_EXCEEDED: '保存容量の上限に達しています。不要な動画を削除するか、管理者に連絡してください。',
  EMPTY_BODY: 'ファイルの内容が空です。',
  UPLOAD_ABORTED: 'アップロードが中断されました。',
  AI_IMAGE_DISABLED: 'AI画像生成は現在無効になっています。',
  EXTERNAL_AI_NOT_PERMITTED:
    'この動画は外部AI処理の許可が「許可あり」になっていないため、外部サービスでの画像生成はできません。',
  DAILY_LIMIT_EXCEEDED: '本日のAI画像生成枚数の上限に達しました。',
  BUDGET_EXCEEDED: '今月のAI利用予算の上限を超えるため、実行できません。',
  CONCURRENCY_LIMIT: '実行中の画像生成ジョブが上限に達しています。完了してからもう一度お試しください。',
  COUNT_LIMIT_EXCEEDED: '一度に生成できる枚数の上限を超えています。',
  CONFIRMATION_REQUIRED: 'すべての確認項目にチェックを入れてください。',
  DUPLICATE_CHARGE_RISK:
    '前回のリクエストがすでに課金されている可能性があります。提供元の利用状況を確認し、二重課金の可能性を了承したうえで再実行してください。',
  EXTERNAL_OUTCOME_UNKNOWN:
    '外部AIサービスの処理結果を確認できませんでした（課金されている可能性があります）。',
  PROXY_NOT_READY: '再生用の動画を準備中です。しばらくお待ちください。',
  PROXY_TIMELINE_MISMATCH: '再生用動画の長さが元動画と一致しませんでした。',
  TIMESTAMP_OUT_OF_RANGE: '指定した時刻が動画の長さを超えています。',
  FRAME_NOT_AVAILABLE: '指定した位置の静止画を取得できませんでした。',
  CROP_OUT_OF_RANGE: '切り抜き範囲が画像の外にはみ出しています。',
  INVALID_TRANSCRIPT: '指定した文字起こしはこの動画のものではありません。',
  INVALID_IMAGE: '指定した画像の一部がこの動画のものではありません。',
  NOTHING_TO_EXPORT: '出力対象がありません。文字起こしを選ぶか、画像を1枚以上「採用」にしてください。',
  UNKNOWN_SEGMENT: '存在しないセグメントが指定されました。最新の内容を読み込み直してください。',
  UNKNOWN_USER: '存在しない、または無効な利用者が含まれています。',
  INVALID_JOB_STATE: 'このジョブは現在の状態ではその操作ができません。',
  NOT_CANCELLABLE: '削除ジョブはキャンセルできません。',
  TARGET_DELETED: '対象はすでに削除されています。',
  DEPENDENCY_CHANGED: '処理の途中で元データが変更されたため中止しました。もう一度実行してください。',
  LOGIN_ID_TAKEN: 'このログインIDはすでに使われています。',
  LAST_ADMIN: '有効な管理者が1人もいなくなるため、変更できません。',
  PROVIDER_NOT_INSTALLED: '処理エンジンがサーバーに導入されていません。管理者に連絡してください。',
  PROVIDER_NOT_CONFIGURED: '処理エンジンの設定が完了していません。管理者に連絡してください。',
  PROVIDER_NOT_SELECTED: '画像生成サービスが選定されていません。',
  PROVIDER_UNAVAILABLE: '外部サービスに接続できませんでした。時間をおいて再実行してください。',
  PROVIDER_REJECTED: '外部サービスがリクエストを受け付けませんでした。指示文の内容を見直してください。',
  MEDIA_COMMAND_FAILED: '動画の処理に失敗しました。',
  FILE_DELETE_FAILED: 'ファイルの削除に失敗しました。再実行してください。',
  WORKER_LOST: '処理ワーカーが応答しなくなったため中断されました。再実行してください。',
  TIMEOUT: '処理が時間内に終わりませんでした。',
  DB_UNAVAILABLE: 'データベースに接続できません。しばらくしてからお試しください。',
  NOT_IMPLEMENTED: 'この機能はまだ利用できません。',
  INTERNAL_ERROR: 'サーバー内部でエラーが発生しました。',
};

/** Japanese label for an error / job error code, or null when we have no translation. */
export function codeMessage(code: string | null | undefined): string | null {
  if (!code) return null;
  return MESSAGES[code] ?? null;
}

/** User-facing message: mapped Japanese text, else the server message plus the request id for support. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const mapped = MESSAGES[error.code];
    if (mapped) return mapped;
    const base = error.message || `エラーが発生しました（${error.code}）`;
    return error.requestId ? `${base}（リクエストID: ${error.requestId}）` : base;
  }
  return '予期しないエラーが発生しました。';
}

export function isApiError(error: unknown, code?: string): error is ApiError {
  return error instanceof ApiError && (code === undefined || error.code === code);
}
