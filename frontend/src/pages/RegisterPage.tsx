import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useAuth } from "../hooks/AuthProvider";
import { ApiError } from "../services/http";
import { mapApiValidationFields, validateRegistrationFields, type AuthFieldErrors } from "../services/authValidation";
import FieldError from "../components/auth/FieldError";
import Icon from "../components/icons/Icon";

export default function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [formMessage, setFormMessage] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const submissionLock = useRef(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submissionLock.current) return;

    const formData = new FormData(event.currentTarget);
    const name = String(formData.get("name") ?? "");
    const email = String(formData.get("email") ?? "");
    const password = String(formData.get("password") ?? "");
    const errors = validateRegistrationFields(name, email, password);
    setFieldErrors(errors);
    setFormMessage("");
    if (Object.keys(errors).length > 0) {
      document.getElementById(`register-${Object.keys(errors)[0]}`)?.focus();
      return;
    }

    submissionLock.current = true;
    setIsSubmitting(true);
    try {
      await register({ name: name.trim(), email, password });
      navigate("/login", { replace: true, state: { registrationComplete: true } });
    } catch (error) {
      if (error instanceof ApiError && error.code === "validation") {
        setFieldErrors(mapApiValidationFields(error, true));
        setFormMessage(error.message);
      } else {
        setFormMessage(error instanceof ApiError
          ? error.message
          : "We could not create your account. Try again later.");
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
        <section className="auth-content" aria-labelledby="register-title">
          <p className="section-kicker">Account access</p>
          <h1 id="register-title">Create account</h1>
          <p className="auth-description">Create an account to keep your service inventory scoped to you.</p>
          <form className="form-grid" aria-label="Create account" noValidate onSubmit={handleSubmit}>
            {formMessage && <p className="form-feedback" role="alert">{formMessage}</p>}
            <div className="field field--wide">
              <label className="field-label" htmlFor="register-name">Name</label>
              <input
                id="register-name"
                name="name"
                type="text"
                autoComplete="name"
                minLength={1}
                maxLength={100}
                required
                aria-invalid={Boolean(fieldErrors.name)}
                aria-describedby={fieldErrors.name ? "register-name-error" : undefined}
              />
              <FieldError id="register-name-error" message={fieldErrors.name} />
            </div>
            <div className="field field--wide">
              <label className="field-label" htmlFor="register-email">Email</label>
              <input
                id="register-email"
                name="email"
                type="email"
                autoComplete="email"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={254}
                required
                aria-invalid={Boolean(fieldErrors.email)}
                aria-describedby={fieldErrors.email ? "register-email-error" : undefined}
              />
              <FieldError id="register-email-error" message={fieldErrors.email} />
            </div>
            <div className="field field--wide">
              <label className="field-label" htmlFor="register-password">Password</label>
              <input
                id="register-password"
                name="password"
                type="password"
                autoComplete="new-password"
                minLength={12}
                maxLength={128}
                required
                aria-invalid={Boolean(fieldErrors.password)}
                aria-describedby={fieldErrors.password ? "register-password-help register-password-error" : "register-password-help"}
              />
              <p className="field-help" id="register-password-help">Use 12 to 128 characters.</p>
              <FieldError id="register-password-error" message={fieldErrors.password} />
            </div>
            <button className="button button--primary button--full field--wide" type="submit" disabled={isSubmitting}>
              {isSubmitting ? "Creating account…" : "Create account"}
            </button>
          </form>
          <p className="auth-switch">Already registered? <Link className="text-link" to="/login">Sign in</Link></p>
        </section>
      </div>
    </main>
  );
}
