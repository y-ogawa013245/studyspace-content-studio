import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { adminApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Role, User, UserPatch } from '../../api/types';
import { Badge, ErrorNotice, Loading } from '../../components/Feedback';
import { Modal } from '../../components/Modal';
import { useToast } from '../../components/toastContext';
import { useCurrentUser } from '../auth/useAuth';

const MIN_PASSWORD = 12;

export function UsersTab() {
  const me = useCurrentUser();
  const queryClient = useQueryClient();
  const toast = useToast();
  const users = useQuery({ queryKey: keys.admin.users, queryFn: adminApi.users });
  const [loginId, setLoginId] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<Role>('EDITOR');
  const [resetTarget, setResetTarget] = useState<User | null>(null);
  const [newPassword, setNewPassword] = useState('');

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: keys.admin.users });
    void queryClient.invalidateQueries({ queryKey: keys.users });
  };

  const create = useMutation({
    mutationFn: () => adminApi.createUser({ login_id: loginId.trim(), password, role }),
    onSuccess: (user) => {
      toast.success(`利用者「${user.login_id}」を作成しました。`);
      setLoginId('');
      setPassword('');
      setRole('EDITOR');
      refresh();
    },
  });

  const patch = useMutation({
    mutationFn: ({ id, body }: { id: string; body: UserPatch }) => adminApi.patchUser(id, body),
    onSuccess: () => {
      toast.success('利用者を更新しました。');
      setResetTarget(null);
      setNewPassword('');
      refresh();
    },
    onError: (error) => {
      if (!resetTarget) toast.error(error);
    },
  });

  const onCreate = (event: FormEvent) => {
    event.preventDefault();
    create.mutate();
  };

  return (
    <div className="stack">
      <p className="muted small">
        利用者の新規登録は管理者のみが行えます。管理者は全ての動画を、編集者は自分の動画と共有された動画のみを利用できます。
      </p>
      <ErrorNotice error={users.error} />
      {users.isLoading && <Loading />}
      {users.data && (
        <div className="table-wrap">
          <table className="table" data-testid="users-table">
            <thead>
              <tr>
                <th>ログインID</th>
                <th>ロール</th>
                <th>状態</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {users.data.map((user) => (
                <tr key={user.id}>
                  <td>
                    {user.login_id}
                    {user.id === me.id && <span className="muted small">（自分）</span>}
                  </td>
                  <td>
                    <select
                      value={user.role}
                      onChange={(event) => patch.mutate({ id: user.id, body: { role: event.target.value as Role } })}
                      disabled={patch.isPending}
                      aria-label={`${user.login_id} のロール`}
                    >
                      <option value="ADMIN">管理者</option>
                      <option value="EDITOR">編集者</option>
                    </select>
                  </td>
                  <td>{user.is_active ? <Badge tone="success">有効</Badge> : <Badge tone="neutral">無効</Badge>}</td>
                  <td>
                    <div className="row-actions">
                      <button
                        type="button"
                        className="btn btn-small"
                        onClick={() => patch.mutate({ id: user.id, body: { is_active: !user.is_active } })}
                        disabled={patch.isPending}
                      >
                        {user.is_active ? '無効にする' : '有効にする'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-small"
                        onClick={() => {
                          patch.reset();
                          setNewPassword('');
                          setResetTarget(user);
                        }}
                      >
                        パスワード再設定
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <form className="fieldset stack" onSubmit={onCreate}>
        <h3>利用者を追加</h3>
        <div className="form-grid">
          <label className="field">
            <span>ログインID（半角英数字と _ . @ -、3文字以上）</span>
            <input
              value={loginId}
              onChange={(event) => setLoginId(event.target.value)}
              pattern="[A-Za-z0-9_.@\-]+"
              minLength={3}
              maxLength={100}
              required
              autoComplete="off"
              data-testid="new-user-login"
            />
          </label>
          <label className="field">
            <span>初期パスワード（{MIN_PASSWORD}文字以上）</span>
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              minLength={MIN_PASSWORD}
              maxLength={200}
              required
              autoComplete="new-password"
              data-testid="new-user-password"
            />
          </label>
          <label className="field">
            <span>ロール</span>
            <select value={role} onChange={(event) => setRole(event.target.value as Role)}>
              <option value="EDITOR">編集者</option>
              <option value="ADMIN">管理者</option>
            </select>
          </label>
        </div>
        <ErrorNotice error={create.error} />
        <div>
          <button type="submit" className="btn btn-primary" disabled={create.isPending} data-testid="create-user">
            {create.isPending ? '作成中…' : '利用者を作成'}
          </button>
        </div>
      </form>

      {resetTarget && (
        <Modal
          title={`「${resetTarget.login_id}」のパスワード再設定`}
          onClose={() => setResetTarget(null)}
          footer={
            <>
              <button type="button" className="btn" onClick={() => setResetTarget(null)}>
                キャンセル
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={newPassword.length < MIN_PASSWORD || patch.isPending}
                onClick={() => patch.mutate({ id: resetTarget.id, body: { password: newPassword } })}
              >
                再設定する
              </button>
            </>
          }
        >
          <p className="small">再設定すると、この利用者の他のログイン中セッションは終了します。</p>
          <label className="field">
            <span>新しいパスワード（{MIN_PASSWORD}文字以上）</span>
            <input
              type="password"
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
              minLength={MIN_PASSWORD}
              maxLength={200}
              autoComplete="new-password"
            />
          </label>
          <ErrorNotice error={patch.error} />
        </Modal>
      )}
    </div>
  );
}
