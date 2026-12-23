import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="page-centered">
      <h1>Page not found</h1>
      <p>The page you requested does not exist or you do not have access to it.</p>
      <Link className="btn btn-primary" to="/">
        Go home
      </Link>
    </div>
  );
}
