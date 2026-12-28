# API 仕様

機械可読な定義は [openapi.json](openapi.json)（`backend/app` から生成）。開発環境では `http://localhost:8000/api/v1/docs` で Swagger UI が開く（本番では無効）。

再生成:

```bash
cd backend
uv run python -c "import json; from app.main import app; json.dump(app.openapi(), open('../docs/openapi.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)"
```

## 共通

- ベースパス `/api/v1`。認証はセッション Cookie（`scs_session`）。
- POST / PUT / PATCH / DELETE は `X-CSRF-Token` ヘッダー必須。値は `POST /auth/login` と `GET /auth/me` の `csrf_token`。
- すべての応答に `X-Request-ID` が付く。
- エラー応答:

```json
{"error": {"code": "REVISION_CONFLICT", "message": "…", "request_id": "…", "details": {"current_revision": 3}}}
```

| ステータス | 意味 |
| --- | --- |
| 400 / 422 | 入力不正（422 の `details` に送信値は含めない） |
| 401 | 未認証・セッション切れ |
| 403 | 権限不足、CSRF トークン不正 |
| 404 | 存在しない、または閲覧権限がない、または削除中 |
| 409 | 競合・不正な状態（`REVISION_CONFLICT`, `NO_AUDIO_TRACK`, `AI_IMAGE_DISABLED`, `DUPLICATE_CHARGE_RISK` など） |
| 413 | アップロードサイズ超過 |
| 429 | ログインロック、AI 画像の日次上限・月次予算・同時実行数 |
| 507 | ディスク空き容量・保存上限の不足 |

## 動画アップロード

```http
POST /api/v1/videos?filename=interview.mp4&title=英語の勉強法
Content-Type: application/octet-stream
X-CSRF-Token: …

<ファイルのバイト列そのもの>
```

multipart ではなくボディにファイルを直接送る。サーバーは受信しながらディスクへ書き、SHA-256 を計算し、`ffprobe` で中身を検査する（拡張子は信用しない）。成功すると 201 と動画情報を返し、サムネイル・再生用プロキシ作成の `PROXY_VIDEO` ジョブが自動で登録される。

## 非同期ジョブ

登録系は `202 Accepted`:

```json
{"job_id": "UUID", "status": "WAITING", "status_url": "/api/v1/jobs/UUID"}
```

`GET /jobs/{job_id}` を 2〜5 秒間隔でポーリングする。`progress` は 0〜1、分からないときは `null`。完了時の `result`:

| 種別 | result |
| --- | --- |
| `TRANSCRIBE` | `transcript_id`, `segments` |
| `EXTRACT_FRAMES` | `image_ids`, `candidates`, `skipped{existing,poor_quality,similar,unavailable}` |
| `EXTRACT_FRAME` / `GENERATE_IMAGE` | `image_ids` |
| `EXPORT_ZIP` | `export_id` |

主な `error_code`: `NO_AUDIO_TRACK`, `MEDIA_COMMAND_FAILED`, `TIMEOUT`, `PROXY_TIMELINE_MISMATCH`, `PROVIDER_NOT_INSTALLED`, `DEPENDENCY_CHANGED`（指定した文字起こし版・画像が変わった）, `TARGET_DELETED`, `WORKER_LOST`, `AI_IMAGE_DISABLED`, `EXTERNAL_AI_NOT_PERMITTED`, `PROVIDER_REJECTED`, `PROVIDER_UNAVAILABLE`, `EXTERNAL_OUTCOME_UNKNOWN`, `FILE_DELETE_FAILED`。

`POST /jobs/{id}/retry` は失敗・キャンセル済みジョブを**新しいジョブ**として再登録する。`EXTERNAL_OUTCOME_UNKNOWN` の場合は `{"acknowledge_possible_duplicate_charge": true}` が必要。

## 文字起こしの保存

```http
PATCH /api/v1/transcripts/{id}
{"revision": 3,
 "segments": [{"segment_id": "…", "edited_text": "…", "speaker_label": "回答者"}],
 "sections": [{"title": "…", "question": "…", "answer": "…", "source_segment_ids": ["…"]}]}
```

- `revision` が現在値と違えば 409（`If-Match` に ETag を付けても同じ検証をする）。成功すると `revision` が 1 増える。
- `raw_text` は変更できない。`edited_text: null` で「未編集」に戻る。
- `sections` を送ると質問・回答セクション全体を置き換える。送らなければ変更しない。

## AI 画像生成

1. `GET /videos/{id}/images/generate/preview?count=N` で、有効かどうか・外部送信の有無・概算費用・残り上限を取得して利用者に見せる。
2. `POST /videos/{id}/images/generate` に `prompt`, `preset`, `count` と 3 つの確認フラグ（`confirm_external_send`, `confirm_cost`, `confirm_no_personal_info`）をすべて `true` で送る。

受付時に利用量を予約し、上限を超える依頼は 429 で拒否する。`AI_IMAGE_ENABLED=false`（既定）の環境では常に 409 `AI_IMAGE_DISABLED` で、プロバイダーは一切呼ばれない。
