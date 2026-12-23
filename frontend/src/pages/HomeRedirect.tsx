import { Navigate } from "react-router-dom";

import { useAuth } from "../auth/useAuth";
import { EmptyState } from "../components/States";

export function HomeRedirect() {
  const { me } = useAuth();
  const first = me?.memberships[0];
  if (!first) {
    return (
      <EmptyState title="No organizations yet">
        Your account has no organization memberships. Ask an owner to add you or sign out
        and sign back in with GitHub to create a personal organization.
      </EmptyState>
    );
  }
  return <Navigate to={`/organizations/${first.organization_id}/repositories`} replace />;
}
