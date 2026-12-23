import { BrowserRouter, Route, Routes } from "react-router-dom";

import { AuthProvider } from "./auth/AuthProvider";
import { AppShell } from "./components/AppShell";
import { RequireAuth } from "./components/RequireAuth";
import { GitHubIntegrationPage } from "./pages/GitHubIntegrationPage";
import { HomeRedirect } from "./pages/HomeRedirect";
import { LoginPage } from "./pages/LoginPage";
import { MembersPage } from "./pages/MembersPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { RepositoriesPage } from "./pages/RepositoriesPage";
import { RepositoryPage } from "./pages/RepositoryPage";
import { RunDetailPage } from "./pages/RunDetailPage";

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <AppShell />
          </RequireAuth>
        }
      >
        <Route path="/" element={<HomeRedirect />} />
        <Route path="/organizations/:organizationId/repositories" element={<RepositoriesPage />} />
        <Route
          path="/organizations/:organizationId/repositories/:repositoryId"
          element={<RepositoryPage />}
        />
        <Route
          path="/organizations/:organizationId/repositories/:repositoryId/runs/:runId"
          element={<RunDetailPage />}
        />
        <Route path="/organizations/:organizationId/github" element={<GitHubIntegrationPage />} />
        <Route path="/organizations/:organizationId/members" element={<MembersPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </BrowserRouter>
  );
}
