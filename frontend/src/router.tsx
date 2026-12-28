import { createBrowserRouter, Navigate } from 'react-router-dom';
import { RequireAdmin, RequireAuth } from './components/Layout';
import { AdminPage } from './features/admin/AdminPage';
import { LoginPage } from './features/auth/LoginPage';
import { VideoEditorPage } from './features/editor/VideoEditorPage';
import { DashboardPage } from './features/videos/DashboardPage';

export const router = createBrowserRouter([
  { path: '/login', element: <LoginPage /> },
  {
    path: '/',
    element: <RequireAuth />,
    children: [
      { index: true, element: <DashboardPage /> },
      { path: 'videos/:videoId', element: <VideoEditorPage /> },
      { path: 'admin', element: <RequireAdmin />, children: [{ index: true, element: <AdminPage /> }] },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
]);
