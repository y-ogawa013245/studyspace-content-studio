import { useState, type FormEvent } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { ErrorNotice, Loading } from '../../components/Feedback';
import { useLogin, useMe } from './useAuth';

export function LoginPage() {
  const me = useMe();
  const login = useLogin();
  const location = useLocation();
  const [loginId, setLoginId] = useState('');
  const [password, setPassword] = useState('');

  if (me.isLoading) return <Loading />;
  if (me.data) {
    const from = (location.state as { from?: string } | null)?.from;
    return <Navigate to={from && from !== '/login' ? from : '/'} replace />;
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    login.mutate({ loginId: loginId.trim(), password }, { onSettled: () => setPassword('') });
  };

  return (
    <main className="login-page">
      <form className="card login-card" onSubmit={onSubmit}>
        <h1>StudySpace Content Studio</h1>
        <p className="muted">インタビュー動画の文字起こし・記事用画像の制作ツール</p>
        <ErrorNotice error={login.error ?? me.error} />
        <label className="field">
          <span>ログインID</span>
          <input
            name="login_id"
            autoComplete="username"
            value={loginId}
            onChange={(event) => setLoginId(event.target.value)}
            required
            maxLength={100}
            autoFocus
          />
        </label>
        <label className="field">
          <span>パスワード</span>
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
            maxLength={200}
          />
        </label>
        <button type="submit" className="btn btn-primary btn-block" disabled={login.isPending}>
          {login.isPending ? 'ログイン中…' : 'ログイン'}
        </button>
        <p className="muted small">アカウントの発行は管理者が行います（利用者による新規登録はできません）。</p>
      </form>
    </main>
  );
}
