import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ApiError } from "../../services/http";
import { serviceErrorMessage } from "../../services/serviceApi";
import type { CreateServiceInput, Service, UpdateServiceInput } from "../../types/service";

const MAX_DESCRIPTION_LENGTH = 1000;
type ServiceField = "name" | "url" | "description" | "is_active";
type FieldErrors = Partial<Record<ServiceField, string>>;

type ServiceFormProps =
  | {
      mode: "create";
      onSubmit: (payload: CreateServiceInput) => Promise<void>;
    }
  | {
      mode: "edit";
      initialService: Service;
      onSubmit: (payload: UpdateServiceInput) => Promise<void>;
    };

export default function ServiceForm(props: ServiceFormProps) {
  const initialService = props.mode === "edit" ? props.initialService : undefined;
  const submissionLock = useRef(false);
  const [name, setName] = useState(initialService?.name ?? "");
  const [url, setUrl] = useState(initialService?.url ?? "");
  const [description, setDescription] = useState(initialService?.description ?? "");
  const [isActive, setIsActive] = useState(initialService?.is_active ?? true);
  const [submitting, setSubmitting] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [formNotice, setFormNotice] = useState<string | null>(null);
  const descriptionLength = Array.from(description).length;
  const descriptionIsTooLong = descriptionLength > MAX_DESCRIPTION_LENGTH;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submissionLock.current) return;

    const trimmedName = name.trim();
    const trimmedUrl = url.trim();
    const nextErrors: FieldErrors = {};
    if (!trimmedName || trimmedName.length > 150) {
      nextErrors.name = "Enter a name from 1 to 150 characters.";
    }
    if (descriptionIsTooLong) {
      nextErrors.description = "Description must be 1000 characters or fewer.";
    }
    try {
      const parsedUrl = new URL(trimmedUrl);
      if (!["http:", "https:"].includes(parsedUrl.protocol)) nextErrors.url = "Use an HTTP or HTTPS URL.";
      else if (parsedUrl.username || parsedUrl.password) nextErrors.url = "Remove credentials from the URL.";
    } catch {
      nextErrors.url = "Enter a valid HTTP or HTTPS URL.";
    }
    if (Object.keys(nextErrors).length > 0) {
      setErrors(nextErrors);
      setFormNotice(null);
      setFormError(null);
      return;
    }

    const normalizedDescription = description.trim() || null;
    const changes: UpdateServiceInput | null = initialService ? (() => {
      const updatedFields: UpdateServiceInput = {};
      if (trimmedName !== initialService.name) updatedFields.name = trimmedName;
      if (trimmedUrl !== initialService.url) updatedFields.url = trimmedUrl;
      if (normalizedDescription !== (initialService.description ?? null)) {
        updatedFields.description = normalizedDescription;
      }
      if (isActive !== initialService.is_active) updatedFields.is_active = isActive;
      return updatedFields;
    })() : null;
    if (changes && Object.keys(changes).length === 0) {
      setFormNotice("No changes to save.");
      setFormError(null);
      return;
    }

    submissionLock.current = true;
    setSubmitting(true);
    setErrors({});
    setFormError(null);
    setFormNotice(null);
    try {
      if (props.mode === "edit" && initialService) {
        await props.onSubmit(changes ?? {});
      } else if (props.mode === "create") {
        await props.onSubmit({
          name: trimmedName,
          url: trimmedUrl,
          ...(normalizedDescription ? { description: normalizedDescription } : {}),
          is_active: isActive,
        });
      }
    } catch (error) {
      if (error instanceof ApiError && error.code === "validation") {
        const serverErrors: FieldErrors = {};
        for (const field of error.validationFields) {
          if (field === "name" || field === "url" || field === "description" || field === "is_active") {
            serverErrors[field] = "Please check this value.";
          }
        }
        setErrors(serverErrors);
      }
      setFormError(serviceErrorMessage(error, props.mode === "create" ? "create" : "update"));
    } finally {
      submissionLock.current = false;
      setSubmitting(false);
    }
  }

  function updateField(field: ServiceField) {
    setErrors((current) => ({ ...current, [field]: undefined }));
    setFormError(null);
    setFormNotice(null);
  }

  const formLabel = props.mode === "create" ? "Add a service" : "Edit service";

  return (
    <section className="form-section" aria-labelledby="service-form-title">
      <div className="form-section-heading">
        <h2 id="service-form-title">{props.mode === "create" ? "Service details" : "Edit service details"}</h2>
      </div>
      <form className="form-grid" aria-label={formLabel} onSubmit={handleSubmit} noValidate>
        <div className="field field--wide">
          <label className="field-label" htmlFor="service-name">Name</label>
          <input
            id="service-name" name="name" type="text" maxLength={150} required
            value={name} onChange={(event) => { setName(event.target.value); updateField("name"); }}
            aria-invalid={Boolean(errors.name)} aria-describedby={errors.name ? "service-name-error" : undefined}
            placeholder="Public API"
          />
          {errors.name && <p className="field-error" id="service-name-error">{errors.name}</p>}
        </div>
        <div className="field field--wide">
          <label className="field-label" htmlFor="service-url">Endpoint URL</label>
          <input
            id="service-url" name="url" type="url" required
            value={url} onChange={(event) => { setUrl(event.target.value); updateField("url"); }}
            aria-invalid={Boolean(errors.url)} aria-describedby={errors.url ? "service-url-error" : "service-url-help"}
            placeholder="https://example.com/health"
          />
          <p className="field-help" id="service-url-help">Use an HTTP or HTTPS endpoint. Do not include credentials in the URL.</p>
          {errors.url && <p className="field-error" id="service-url-error">{errors.url}</p>}
        </div>
        <div className="field field--wide">
          <label className="field-label" htmlFor="service-description">Description <span>Optional</span></label>
          <textarea
            id="service-description" name="description" rows={3} value={description}
            onChange={(event) => {
              const value = event.target.value;
              const characterCount = Array.from(value).length;
              setDescription(value);
              setErrors((current) => ({
                ...current,
                description: characterCount > MAX_DESCRIPTION_LENGTH
                  ? "Description must be 1000 characters or fewer."
                  : undefined,
              }));
              setFormError(null);
              setFormNotice(null);
            }}
            aria-invalid={Boolean(errors.description) || descriptionIsTooLong}
            aria-describedby={errors.description
              ? "service-description-help service-description-error"
              : "service-description-help"}
            placeholder="Purpose or team responsible for this endpoint"
          />
          <p
            className={descriptionIsTooLong ? "field-error" : "field-help"}
            id="service-description-help"
            aria-live="polite"
          >
            {descriptionIsTooLong
              ? "Description exceeds the 1000 character limit. "
              : "Maximum 1000 characters. "}
            {descriptionLength}/1000
          </p>
          {errors.description && <p className="field-error" id="service-description-error">{errors.description}</p>}
        </div>
        <label className="schedule-option field--wide" htmlFor="service-active">
          <input
            id="service-active" name="is_active" type="checkbox" checked={isActive}
            onChange={(event) => { setIsActive(event.target.checked); updateField("is_active"); }}
          />
          <span>
            <strong>Include in scheduled monitoring</strong>
            <small>Turning this off pauses scheduled checks. Manual checks remain available.</small>
          </span>
        </label>
        {formError && <p className="form-feedback field--wide" role="alert">{formError}</p>}
        {formNotice && <p className="form-note field--wide" role="status">{formNotice}</p>}
        <div className="form-actions field--wide">
          <Link className="button button--secondary" to="/services">Cancel</Link>
          <button className="button button--primary" type="submit" disabled={submitting}>
            {submitting ? "Saving…" : props.mode === "create" ? "Save service" : "Save changes"}
          </button>
        </div>
      </form>
    </section>
  );
}
