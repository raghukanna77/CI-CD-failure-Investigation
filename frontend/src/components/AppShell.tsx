import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/useAuth";
import { hasRole } from "../lib/format";
import { safeAvatarUrl } from "../lib/security";

export function AppShell() {
  const { me, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const match = /^\/organizations\/([^/]+)/.exec(location.pathname);
  const currentOrgId = match?.[1] ?? "";
  const memberships = me?.memberships ?? [];
  const currentMembership = memberships.find((item) => item.organization_id === currentOrgId);

  const onLogout = async () => {
    await logout();
    navigate("/login", { replace: true });
  };

  const avatar = safeAvatarUrl(me?.user.avatar_url);
  const initials = (me?.user.name || me?.user.login || "?").slice(0, 2).toUpperCase();

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand-group">
            <NavLink to="/" className="brand" aria-label="CI Failure Investigator home">
              <span className="brand-mark" aria-hidden="true">
                CI
              </span>
              <span className="brand-text">
                Failure <strong>Investigator</strong>
              </span>
            </NavLink>

            {memberships.length > 0 ? (
              <label className="org-switcher">
                <span className="sr-only">Organization</span>
                <select
                  aria-label="Organization"
                  value={currentOrgId}
                  onChange={(event) => {
                    if (event.target.value) {
                      navigate(`/organizations/${event.target.value}/repositories`);
                    }
                  }}
                >
                  {memberships.map((membership) => (
                    <option key={membership.organization_id} value={membership.organization_id}>
                      {membership.organization_name} ({membership.role})
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
          </div>

          <div className="user-group">
            {me ? (
              <div className="user-chip" title={me.user.login}>
                {avatar ? (
                  <img className="avatar" src={avatar} alt="" width={28} height={28} />
                ) : (
                  <span className="avatar avatar-fallback" aria-hidden="true">
                    {initials}
                  </span>
                )}
                <span className="user-login">{me.user.login}</span>
              </div>
            ) : null}
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => void onLogout()}>
              Sign out
            </button>
          </div>
        </div>

        {currentOrgId && currentMembership ? (
          <nav className="org-nav" aria-label="Organization navigation">
            <div className="org-nav-inner">
              <span className="org-nav-name">{currentMembership.organization_name}</span>
              <NavLink
                to={`/organizations/${currentOrgId}/repositories`}
                className={({ isActive }) => `nav-tab${isActive ? " active" : ""}`}
              >
                Repositories
              </NavLink>
              <NavLink
                to={`/organizations/${currentOrgId}/github`}
                className={({ isActive }) => `nav-tab${isActive ? " active" : ""}`}
              >
                GitHub integration
              </NavLink>
              <NavLink
                to={`/organizations/${currentOrgId}/members`}
                className={({ isActive }) => `nav-tab${isActive ? " active" : ""}`}
              >
                Members
              </NavLink>
              {hasRole(currentMembership.role, "viewer") ? (
                <span className="role-pill">{currentMembership.role}</span>
              ) : null}
            </div>
          </nav>
        ) : null}
      </header>

      <main className="main-content">
        <Outlet />
      </main>
      <footer className="footer">
        <span>Evidence-backed CI diagnosis. Deterministic engine — no guesswork.</span>
      </footer>
    </div>
  );
}
