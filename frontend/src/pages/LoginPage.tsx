import { Navigate } from "react-router-dom";

import { useAuth } from "../auth/useAuth";

export function LoginPage() {
  const { status, loginUrl } = useAuth();
  if (status === "authenticated") {
    return <Navigate to="/" replace />;
  }
  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-mark" aria-hidden="true">
          CI
        </div>
        <p className="eyebrow">CI Failure Investigator</p>
        <h1>Understand why your CI failed.</h1>
        <p className="login-copy">
          Connect GitHub, ingest failed workflow runs and logs, and get a deterministic,
          evidence-backed diagnosis with historical comparison and ranked hypotheses — no
          black-box guessing.
        </p>
        <ul className="login-points">
          <li>Bounded, redacted log ingestion</li>
          <li>Deterministic failure classification and comparison</li>
          <li>Traceable evidence and uncertainty for every hypothesis</li>
        </ul>
        <a className="btn btn-primary btn-lg login-button" href={loginUrl}>
          Sign in with GitHub
        </a>
        <p className="login-fineprint">
          Authentication uses GitHub OAuth. Your session cookie is HttpOnly and never
          accessible to page scripts.
        </p>
      </div>
    </div>
  );
}
