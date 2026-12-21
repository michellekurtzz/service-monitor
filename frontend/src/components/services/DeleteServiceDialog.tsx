import { useEffect, useRef, type KeyboardEvent } from "react";

type DeleteServiceDialogProps = {
  serviceName: string;
  pending: boolean;
  error: string | null;
  onCancel: () => void;
  onConfirm: () => void;
};

export default function DeleteServiceDialog({
  serviceName,
  pending,
  error,
  onCancel,
  onConfirm,
}: DeleteServiceDialogProps) {
  const dialogRef = useRef<HTMLElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    cancelRef.current?.focus();
  }, []);

  function handleKeyDown(event: KeyboardEvent<HTMLElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      if (!pending) onCancel();
      return;
    }
    if (event.key !== "Tab") return;

    const focusable = dialogRef.current?.querySelectorAll<HTMLElement>("button:not(:disabled)");
    if (!focusable?.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  return (
    <div className="confirmation-backdrop">
      <section
        ref={dialogRef}
        className="confirmation-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="delete-service-title"
        aria-describedby="delete-service-description"
        tabIndex={-1}
        onKeyDown={handleKeyDown}
      >
        <h2 id="delete-service-title">Delete {serviceName}?</h2>
        <p id="delete-service-description">This permanently deletes the service and cannot be undone.</p>
        {error && <p className="form-feedback" role="alert">{error}</p>}
        <div className="confirmation-actions">
          <button ref={cancelRef} className="button button--secondary" type="button" onClick={onCancel} disabled={pending}>
            Cancel
          </button>
          <button className="button button--danger" type="button" onClick={onConfirm} disabled={pending}>
            {pending ? "Deleting…" : "Delete service"}
          </button>
        </div>
      </section>
    </div>
  );
}
