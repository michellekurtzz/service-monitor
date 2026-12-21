import { Link } from "react-router";
import Icon from "../components/icons/Icon";

export default function NotFoundPage() {
  return (
    <main className="not-found-page">
      <Link className="brand brand--not-found" to="/" aria-label="Service Monitor home">
        <span className="brand-mark"><Icon name="activity" size={21} /></span>
        <span className="brand-name">Service Monitor</span>
      </Link>
      <p className="section-kicker">404 · Page not found</p>
      <h1>This route is not available</h1>
      <p className="page-description">The address may have changed, or the page may not exist.</p>
      <Link className="button button--secondary not-found-action" to="/">
        <Icon name="arrow-left" size={15} />
        Return to dashboard
      </Link>
    </main>
  );
}
