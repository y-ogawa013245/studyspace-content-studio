import { NavLink, Navigate, Outlet, useLocation } from 'react-router-dom';
import { useLogout, useMe } from '../features/auth/useAuth';
import { ErrorNotice, Loading } from './Feedback';

/** Guards every signed-in screen: no session (or a 401 from any request) sends the user to the login screen. */
export function RequireAuth() {
  const me = useMe();
  const location = useLocation();
  if (me.isLoading) return <Loading />;
  if (me.error) return <ErrorNotice error={me.error} />;
  if (!me.data) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <AppLayout />;
}

export function RequireAdmin() {
  const me = useMe();
  if (me.data?.user.role !== 'ADMIN') return <Navigate to="/" replace />;
  return <Outlet />;
}

function AppLayout() {
  const me = useMe();
  const logout = useLogout();
  const user = me.data?.user;
  return (
    <div className="app">
      <header className="app-header">
        <NavLink to="/" className="brand">
          StudySpace Content Studio
        </NavLink>
        <nav className="app-nav" aria-label="メインメニュー">
          <NavLink to="/" end>
            動画一覧
          </NavLink>
          {user?.role === 'ADMIN' && <NavLink to="/admin">管理</NavLink>}
        </nav>
        <div className="app-user">
          <span className="small" data-testid="current-user">
            {user?.login_id}（{user?.role === 'ADMIN' ? '管理者' : '編集者'}）
          </span>
          <button type="button" className="btn btn-small" onClick={() => logout.mutate()} disabled={logout.isPending}>
            ログアウト
          </button>
        </div>
      </header>
      <main className="app-main">
        <Outlet />
      </main>
    </div>
  );
}
