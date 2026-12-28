# アーキテクチャ

要件は [requirements.md](requirements.md)。本書は「実際に実装した構成」と、要件書の第一候補から変えた点を記録する。

## 構成

```text
ブラウザ ──HTTPS──▶ 既存リバースプロキシ ──▶ web (nginx: SPA配信 + /api プロキシ)
                                              └─▶ api (FastAPI)  ──▶ PostgreSQL
                                                     │                  ▲
                                                     ▼                  │ ジョブ取得・進捗
                                              非公開ストレージ ◀── worker (独立プロセス)
                                                                    ├ FFmpeg / ffprobe
                                                                    ├ TranscriptionProvider (local_whisper / mock)
                                                                    └ ImageGenerationProvider (mock のみ。実APIは未接続)
```

- API は認証・認可・アップロード受信・ジョブ登録・成果物配信だけを行う。FFmpeg 変換・音声認識・静止画抽出・画像生成・ZIP 作成・削除はすべてワーカーのジョブ。
  - 例外: アップロード直後の `ffprobe` 検査（形式判定に必須、タイムアウト 60 秒）と、既存画像 1 枚のトリミング（`POST /images/{id}/derive`、Pillow で数十 ms）は API 内で同期実行する。
- API とワーカーは `backend/app` の同じコードを使う（同一 Docker イメージ、起動コマンドだけが違う）。

## ディレクトリ

| パス | 役割 |
| --- | --- |
| `backend/app/api/` | REST ルート。`deps.py` に認証・CSRF・リソース単位の認可 |
| `backend/app/schemas/` | Pydantic スキーマ（JSON カラムの検証も兼ねる） |
| `backend/app/models/` | SQLAlchemy モデル |
| `backend/app/repositories/jobs.py` | `JobRepository`: 永続ジョブキュー |
| `backend/app/providers/` | `StorageProvider` / `TranscriptionProvider` / `ImageGenerationProvider` |
| `backend/app/services/` | FFmpeg ラッパー、画像処理、出力整形、利用量・上限、実行時設定 |
| `backend/app/worker/` | ワーカーループ、ジョブハンドラ、一時データ回収 |
| `backend/migrations/` | Alembic |
| `frontend/` | React + TypeScript + Vite |
| `infra/` | nginx 設定、web 用 Dockerfile |

## ジョブキュー

PostgreSQL の `jobs` テーブルだけで実現している（Redis 等の追加サービスなし）。

- **取得**: `SELECT … FOR UPDATE SKIP LOCKED` で 1 件取得し、同一トランザクションで `RUNNING`・`attempt_id`（試行ごとの UUID）・`lease_until` を書く。複数ワーカーが同じジョブを取ることはない。
- **heartbeat**: ワーカーは lease の 1/4 間隔で `lease_until` と進捗を更新する。このとき `CANCEL_REQUESTED` を検知したら処理中の FFmpeg を kill する。
- **ワーカー異常終了**: lease が切れたジョブは次の取得時に回収される。試行回数が残っていれば新しい `attempt_id` で再実行、尽きていれば `FAILED (WORKER_LOST)`。
  - `GENERATE_IMAGE` だけは再実行しない。外部 API に届いたか不明なため `FAILED (EXTERNAL_OUTCOME_UNKNOWN)` とし、人が確認してから再実行する（二重課金防止）。
- **成果物の登録**: ハンドラはまず `tmp/{job_id}/{attempt_id}/` にファイルを作る。登録時に ① ジョブ行をロックして `attempt_id` が自分のものか、② 動画行をロックして `deletion_state = ACTIVE` か、を再確認してからファイルを確定位置へ移動し DB に登録する。古い試行や削除中の動画への書き込みはここで弾かれ、移動済みファイルも巻き戻す。
- **重複登録防止**: 種別・対象・パラメータ（＋任意の `idempotency_key`）のハッシュに、実行中ジョブ限定の部分ユニークインデックスを張っている。同じ依頼を 2 回送ると同じ `job_id` が返る。
- **進捗**: FFmpeg の `-progress` 出力や認識済み時刻から計算できるときだけ数値を入れる。分からない間は `null`（UI は不定表示）。
- **状態遷移**: 要件書 §8 のとおり。ただし誰も実行していない `WAITING` ジョブのキャンセルは、`CANCEL_REQUESTED` を経由せず同一トランザクションで `CANCELLED` にする。

## 削除の順序

動画全体の削除（`DELETE /videos/{id}`）:

1. API: 動画を `DELETING` にし、その動画の他ジョブへ停止要求を出し、`DELETE_VIDEO` ジョブを登録する。この時点から閲覧・ダウンロード・新規ジョブは 404。
2. ワーカー: 他ジョブがまだ動いていれば数秒後に再試行（試行回数は消費しない）。
3. ワーカー: `projects/{video_id}/` 以下のファイルを削除。
4. ワーカー: 動画行を削除（文字起こし・画像・エクスポートは外部キーのカスケードで消える）。その動画の他ジョブ行も、パラメータにプロンプトを含み得るため削除する。
5. 残るもの: `DELETE_VIDEO` ジョブ自身（`target_id` に動画 ID）、`audit_logs`、`usage_records`（本文・プロンプトは含まない）。

ファイル削除が失敗すると動画は `DELETE_FAILED` になり、一覧に状態が表示される。同じ DELETE をもう一度呼ぶか、ジョブの再実行で再開できる（各ステップは冪等）。

文字起こし・画像の個別削除は `DELETE_ASSET` ジョブで、対象を `DELETING`（即時非表示）→ ファイル削除 → 行削除の順。加工画像は親を消しても残り、`origin_kind` と `timestamp_ms` で出典を追える。

## 認証・認可

- セッションは DB 保存（`auth_sessions`）。Cookie は `HttpOnly` / `SameSite=Lax` / 本番では `Secure`。Cookie の値そのものは保存せず、`SESSION_SECRET` による HMAC を保存する。
- 状態を変えるリクエストは `X-CSRF-Token` ヘッダー必須（セッションごとのトークン）。
- パスワードは Argon2id。同一ログイン ID の失敗が 15 分以内に 5 回でロック。
- すべてのリソース取得は `deps.get_video / get_transcript / get_image` を通る。見えない対象は存在の有無にかかわらず 404、見えるが編集権限がなければ 403。
- ADMIN は全件、EDITOR は自分の動画と `video_members` で共有されたもの（VIEW / EDIT）。削除・共有設定・許諾記録の変更は所有者か ADMIN のみ。

## 要件書の第一候補から変えた点

| 項目 | 要件書 | 実装 | 理由 |
| --- | --- | --- | --- |
| シーン検出 | PySceneDetect | FFmpeg の `select='gt(scene,…)'` フィルタ | PySceneDetect は OpenCV を必要とし依存が重い。FFmpeg だけで同等の時刻が得られる。精度が足りなければ差し替え可能（`services/media.detect_scene_changes`） |
| 画質評価 | Pillow / OpenCV | Pillow のみ（輝度平均・エッジ分散・dHash） | 同上 |
| アップロード | 形式の指定なし | リクエストボディにファイルをそのまま送る（`application/octet-stream`） | multipart パーサーの一時ファイルを経由せず、確実にストリーミング保存できる |
| 追加テーブル | — | `auth_sessions`, `login_attempts` | サーバー側セッション失効とログイン試行制限のため |
| 追加カラム | — | `images.origin_kind`, `images.selection`（採用/不採用/候補の3値）, 各 `deletion_state`, `jobs.target_id` ほか | 出典追跡・削除状態の表示のため |
| 追加 API | — | `/videos/{id}/thumbnail`, `/videos/{id}/members`, `/videos/{id}/images/generate/preview`, `/images/{id}/derive`, `/videos/{id}/exports`(GET), `/users`, `/admin/users`, `/admin/jobs`, `/admin/health`, `/health` | 画面要件（§12）を満たすため |

## 未実装（Phase 3 / 承認待ち）

- 実際の画像生成 API アダプター（サービス未選定。`providers/image_generation.py` に追加し `_PROVIDERS` へ登録する）
- 外部音声認識 API アダプター、自動話者分離、AI 整形（`FORMAT_TRANSCRIPT` は `NOT_IMPLEMENTED` で失敗する）
- 再開可能アップロード、S3 互換ストレージ、WordPress 連携
