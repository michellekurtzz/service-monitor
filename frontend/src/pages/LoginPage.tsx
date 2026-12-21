import { useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { normalizeEmail } from "../services/auth";
import { ApiError } from "../services/http";
import { mapApiValidationFields, validateLoginFields, type AuthFieldErrors } from "../services/authValidation";
import { useAuth } from "../hooks/AuthProvider";
import FieldError from "../components/auth/FieldError";
import Icon from "../components/icons/Icon";

type LoginRouteState = {
  registrationComplete?: boolean;
};

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [formMessage, setFormMessage] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const submissionLock = useRef(false);
  const registrationComplete = (location.state as LoginRouteState | null)?.registrationComplete === true;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submissionLock.current) return;

    const formData = new FormData(event.currentTarget);
    const email = String(formData.get("email") ?? "");
    const password = String(formData.get("password") ?? "");
    const errors = validateLoginFields(email, password);
    setFieldErrors(errors);
    setFormMessage("");
    if (Object.keys(errors).length > 0) {
      document.getElementById(`login-${Object.keys(errors)[0]}`)?.focus();
      return;
    }

    submissionLock.current = true;
    setIsSubmitting(true);
    try {
      await login({ email: normalizeEmail(email), password });
      navigate("/dashboard", { replace: true });
    } catch (error) {
      if (error instanceof ApiError && error.code === "validation") {
        const serverErrors = mapApiValidationFields(error, false);
        setFieldErrors(serverErrors);
        setFormMessage(error.message);
      } else {
        setFormMessage(error instanceof ApiError
          ? error.message
          : "We could not sign in. Try again later.");
      }
    } finally {
      submissionLock.current = false;
      setIsSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <div className="auth-shell">
        <Link className="brand brand--auth" to="/" aria-label="Service Monitor home">
          <span className="brand-mark"><Icon name="activity" size={21} /></span>
          <span className="brand-name">Service Monitor</span>
        </Link>
        <section className="auth-content" aria-labelledby="login-title">
          <p className="section-kicker">Account access</p>
          <h1 id="login-title">Sign in</h1>
          <p className="auth-description">Sign in to view and manage services owned by your account.</p>
          {registrationComplete && (
            <p className="form-feedback form-feedback--success" role="status">
              Account created. Sign in with your new credentials.
            </p>
          )}
          <form className="form-grid" aria-label="Sign in" noValidate onSubmit={handleSubmit}>
            {formMessage && <p className="form-feedback" role="alert">{formMessage}</p>}
            <div className="field field--wide">
              <label className="field-label" htmlFor="login-email">Email</label>
              <input
                id="login-email"
                name="email"
                type="email"
                autoComplete="email"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={254}
                required
                aria-invalid={Boolean(fieldErrors.email)}
                aria-describedby={fieldErrors.email ? "login-email-error" : undefined}
              />
              <FieldError id="login-email-error" message={fieldErrors.email} />
            </div>
            <div className="field field--wide">
              <label className="field-label" htmlFor="login-password">Password</label>
              <input
                id="login-password"
                name="password"
                type="password"
                autoComplete="current-password"
                maxLength={128}
                required
                aria-invalid={Boolean(fieldErrors.password)}
                aria-describedby={fieldErrors.password ? "login-password-error" : undefined}
              />
              <FieldError id="login-password-error" message={fieldErrors.password} />
            </div>
            <button className="button button--primary button--full field--wide" type="submit" disabled={isSubmitting}>
              {isSubmitting ? "Signing in…" : "Sign in"}
            </button>
          </form>
          <p className="auth-switch">New to Service Monitor? <Link className="text-link" to="/register">Create an account</Link></p>
        </section>
      </div>
    </main>
  );
}
