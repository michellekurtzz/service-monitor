import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { useOutletContext, useParams } from "react-router";
import EmptyState from "../components/common/EmptyState";
import { useAuth } from "../hooks/AuthProvider";
import {
  checkErrorMessage,
  getServiceChecks,
  getServiceIncidents,
  incidentErrorMessage,
} from "../services/serviceApi";
import type { Incident, IncidentStatus, ServiceCheck } from "../types/service";
import type { ServiceDetailsOutletContext } from "./ServiceDetailsPage";

const pageSize = 50;

type AvailabilityFilter = "all" | "available" | "unavailable";

type HistoryQuery = {
  availability: AvailabilityFilter;
  offset: number;
  checkRevision: number;
};

function checkedAtLabel(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" }).format(date);
}

function CheckResult({ check }: { check: ServiceCheck }) {
  return (
    <article className={`check-result${check.is_available ? " check-result--available" : " check-result--unavailable"}`}>
      <div className="check-result-heading">
        <div>
          <p className="section-kicker">{check.is_available ? "Available" : "Unavailable"}</p>
          <h3>{check.is_available ? "The endpoint responded successfully." : "The check was recorded, but the endpoint was unavailable."}</h3>
        </div>
        <span className={`check-result-badge${check.is_available ? " check-result-badge--available" : " check-result-badge--unavailable"}`}>
          {check.is_available ? "Available" : "Unavailable"}
        </span>
      </div>
      <dl className="check-result-details">
        {check.status_code !== null && <div><dt>HTTP status</dt><dd>{check.status_code}</dd></div>}
        {check.response_time_ms !== null && <div><dt>Response time</dt><dd>{check.response_time_ms} ms</dd></div>}
        <div>
          <dt>Checked at</dt>
          <dd><time dateTime={check.checked_at}>{checkedAtLabel(check.checked_at)}</time></dd>
        </div>
      </dl>
      {!check.is_available && check.error_message && (
        <p className="check-result-error">{check.error_message}</p>
      )}
    </article>
  );
}

function LatestCheck() {
  const { serviceId: rawServiceId } = useParams();
  const { checkRevision } = useOutletContext<ServiceDetailsOutletContext>();
  const serviceId = Number(rawServiceId);
  const { requestAuthenticated } = useAuth();
  const [check, setCheck] = useState<ServiceCheck | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadVersion, setReloadVersion] = useState(0);

  useEffect(() => {
    let current = true;
    setLoading(true);
    setError(null);
    getServiceChecks(requestAuthenticated, serviceId, { limit: 1, offset: 0 }).then((checks) => {
      if (current) setCheck(checks[0] ?? null);
    }).catch((reason: unknown) => {
      if (current) setError(checkErrorMessage(reason, "load"));
    }).finally(() => {
      if (current) setLoading(false);
    });
    return () => { current = false; };
  }, [checkRevision, requestAuthenticated, reloadVersion, serviceId]);

  return (
    <section className="check-overview" aria-labelledby="latest-check-title" aria-busy={loading}>
      <div className="check-section-heading">
        <div>
          <p className="section-kicker">Monitoring</p>
          <h2 id="latest-check-title">Latest check</h2>
        </div>
        <button
          className="inventory-refresh"
          type="button"
          aria-label="Refresh latest check"
          disabled={loading}
          onClick={() => setReloadVersion((version) => version + 1)}
        >
          {loading ? "Loading..." : "Refresh"}
        </button>
      </div>
      {loading && (
        <p className="check-feedback" role="status" aria-live="polite">
          {check ? "Refreshing latest check..." : "Loading latest check..."}
        </p>
      )}
      {error && (
        <div className="check-error" role="alert">
          <p>{error}</p>
          <button className="button button--secondary" type="button" disabled={loading} onClick={() => setReloadVersion((version) => version + 1)}>Retry</button>
        </div>
      )}
      {!loading && !error && !check && (
        <EmptyState icon="activity" title="No checks recorded yet" description="Run a manual check from the service header to record the first result." compact />
      )}
      {check && <CheckResult check={check} />}
    </section>
  );
}

function ChecksHistory() {
  const { serviceId: rawServiceId } = useParams();
  const { checkRevision } = useOutletContext<ServiceDetailsOutletContext>();
  const serviceId = Number(rawServiceId);
  const { requestAuthenticated } = useAuth();
  const [checks, setChecks] = useState<ServiceCheck[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadVersion, setLoadVersion] = useState(0);
  const [historyQuery, setHistoryQuery] = useState<HistoryQuery>({
    availability: "all",
    offset: 0,
    checkRevision,
  });
  const historyRequestInFlight = useRef(false);
  const queryIsCurrent = historyQuery.checkRevision === checkRevision;
  const historyIsLoading = isLoading || !queryIsCurrent;

  useEffect(() => {
    if (historyQuery.checkRevision === checkRevision) return;
    setChecks([]);
    setIsLoading(true);
    setLoadError(null);
    setHistoryQuery((query) => ({ ...query, offset: 0, checkRevision }));
  }, [checkRevision, historyQuery.checkRevision]);

  useEffect(() => {
    let current = true;
    historyRequestInFlight.current = true;
    setIsLoading(true);
    setLoadError(null);
    const isAvailable = historyQuery.availability === "all"
      ? undefined
      : historyQuery.availability === "available";

    getServiceChecks(requestAuthenticated, serviceId, {
      limit: pageSize,
      offset: historyQuery.offset,
      is_available: isAvailable,
    }).then((page) => {
      if (!current) return;
      setChecks(page);
      setHasLoaded(true);
    }).catch((reason: unknown) => {
      if (current) {
        setLoadError(checkErrorMessage(reason, "load"));
        setHasLoaded(true);
      }
    }).finally(() => {
      if (current) {
        setIsLoading(false);
        historyRequestInFlight.current = false;
      }
    });

    return () => { current = false; };
  }, [historyQuery, loadVersion, requestAuthenticated, serviceId]);

  function refreshHistory() {
    if (historyRequestInFlight.current || historyIsLoading) return;
    historyRequestInFlight.current = true;
    setLoadVersion((version) => version + 1);
  }

  function changeAvailability(event: ChangeEvent<HTMLSelectElement>) {
    const availability = event.target.value as AvailabilityFilter;
    setChecks([]);
    setIsLoading(true);
    setLoadError(null);
    setHistoryQuery((query) => ({ ...query, availability, offset: 0 }));
  }

  function changePage(nextOffset: number) {
    setChecks([]);
    setIsLoading(true);
    setLoadError(null);
    setHistoryQuery((query) => ({ ...query, offset: nextOffset }));
  }

  const canGoNext = queryIsCurrent && checks.length === pageSize;
  const emptyTitle = historyQuery.availability === "all"
    ? "No checks recorded yet"
    : "No checks match this filter";
  const emptyDescription = historyQuery.availability === "all"
    ? "Run a manual check to add the first result to this history."
    : `No checks match the ${historyQuery.availability} result filter.`;

  return (
    <section className="checks-section" aria-labelledby="check-history-title" aria-busy={historyIsLoading}>
      <div className="check-section-heading check-history-heading">
        <div>
          <p className="section-kicker">Monitoring</p>
          <h2 id="check-history-title">Check history</h2>
          <p>Results are ordered from newest to oldest. Manual checks are available for paused services too.</p>
        </div>
      </div>

      <div className="check-history-toolbar">
        <label className="check-filter">
          <span>Result</span>
          <select
            aria-label="Filter by availability"
            value={historyQuery.availability}
            disabled={historyIsLoading}
            onChange={changeAvailability}
          >
            <option value="all">All checks</option>
            <option value="available">Available</option>
            <option value="unavailable">Unavailable</option>
          </select>
        </label>
        <button
          className="inventory-refresh"
          type="button"
          aria-label="Refresh check history"
          disabled={historyIsLoading}
          onClick={refreshHistory}
        >
          {historyIsLoading && hasLoaded ? "Refreshing..." : "Refresh history"}
        </button>
      </div>

      {historyIsLoading && (
        <p className="check-feedback" role="status" aria-live="polite">
          {hasLoaded ? "Refreshing check history..." : "Loading check history..."}
        </p>
      )}
      {queryIsCurrent && loadError && (
        <div className="check-error" role="alert">
          <p>{loadError}</p>
          <button className="button button--secondary" type="button" disabled={historyIsLoading} onClick={refreshHistory}>Retry</button>
        </div>
      )}
      {queryIsCurrent && hasLoaded && !loadError && !historyIsLoading && checks.length === 0 && historyQuery.offset === 0 && (
        <EmptyState icon="activity" title={emptyTitle} description={emptyDescription} compact />
      )}
      {queryIsCurrent && hasLoaded && !loadError && !historyIsLoading && checks.length === 0 && historyQuery.offset > 0 && (
        <div className="check-empty-page">
          <p>No additional checks were returned for this page.</p>
          <button className="button button--secondary" type="button" aria-label="Previous check history page" onClick={() => changePage(Math.max(0, historyQuery.offset - pageSize))}>Previous</button>
        </div>
      )}

      {queryIsCurrent && checks.length > 0 && (
        <>
          <div className="check-table-wrap" aria-busy={historyIsLoading}>
            <table className="check-table">
              <thead>
                <tr>
                  <th scope="col">Result</th>
                  <th scope="col">HTTP status</th>
                  <th scope="col">Response time</th>
                  <th scope="col">Checked at</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {checks.map((check) => (
                  <tr key={check.id}>
                    <td data-label="Result">
                      <span className={`check-history-status${check.is_available ? " check-history-status--available" : " check-history-status--unavailable"}`}>
                        {check.is_available ? "Available" : "Unavailable"}
                      </span>
                    </td>
                    <td data-label="HTTP status">{check.status_code === null ? "—" : check.status_code}</td>
                    <td data-label="Response time">{check.response_time_ms === null ? "—" : `${check.response_time_ms} ms`}</td>
                    <td data-label="Checked at"><time dateTime={check.checked_at}>{checkedAtLabel(check.checked_at)}</time></td>
                    <td className="check-history-message" data-label="Details">{check.error_message ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="check-pagination">
            <p>Showing checks {historyQuery.offset + 1}–{historyQuery.offset + checks.length}</p>
            <div>
              <button className="button button--secondary" type="button" aria-label="Previous check history page" disabled={historyQuery.offset === 0 || historyIsLoading} onClick={() => changePage(Math.max(0, historyQuery.offset - pageSize))}>Previous</button>
              {canGoNext && <button className="button button--secondary" type="button" aria-label="Next check history page" disabled={historyIsLoading} onClick={() => changePage(historyQuery.offset + pageSize)}>Next</button>}
            </div>
          </div>
        </>
      )}
    </section>
  );
}

type IncidentFilter = "all" | IncidentStatus;

type IncidentQuery = {
  status: IncidentFilter;
  offset: number;
  checkRevision: number;
};

function IncidentRecord({ incident }: { incident: Incident }) {
  return (
    <article className={`incident-record incident-record--${incident.status}`}>
      <div className="incident-record-heading">
        <div>
          <p className="section-kicker">Incident #{incident.id}</p>
          <h3>{incident.title}</h3>
        </div>
        <span className={`incident-status incident-status--${incident.status}`}>
          {incident.status === "open" ? "Open" : "Resolved"}
        </span>
      </div>
      {incident.description && <p className="incident-description">{incident.description}</p>}
      <dl className="incident-details">
        <div>
          <dt>Opened</dt>
          <dd><time dateTime={incident.opened_at}>{checkedAtLabel(incident.opened_at)}</time></dd>
        </div>
        {incident.status === "resolved" && incident.resolved_at && (
          <div>
            <dt>Resolved</dt>
            <dd><time dateTime={incident.resolved_at}>{checkedAtLabel(incident.resolved_at)}</time></dd>
          </div>
        )}
      </dl>
    </article>
  );
}

function IncidentsHistory() {
  const { serviceId: rawServiceId } = useParams();
  const { checkRevision } = useOutletContext<ServiceDetailsOutletContext>();
  const serviceId = Number(rawServiceId);
  const { requestAuthenticated } = useAuth();
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadVersion, setLoadVersion] = useState(0);
  const [historyQuery, setHistoryQuery] = useState<IncidentQuery>({
    status: "all",
    offset: 0,
    checkRevision,
  });
  const historyRequestInFlight = useRef(false);
  const queryIsCurrent = historyQuery.checkRevision === checkRevision;
  const historyIsLoading = isLoading || !queryIsCurrent;

  useEffect(() => {
    if (historyQuery.checkRevision === checkRevision) return;
    setIncidents([]);
    setIsLoading(true);
    setLoadError(null);
    setHistoryQuery((query) => ({ ...query, offset: 0, checkRevision }));
  }, [checkRevision, historyQuery.checkRevision]);

  useEffect(() => {
    let current = true;
    historyRequestInFlight.current = true;
    setIsLoading(true);
    setLoadError(null);

    getServiceIncidents(requestAuthenticated, serviceId, {
      limit: pageSize,
      offset: historyQuery.offset,
      status: historyQuery.status === "all" ? undefined : historyQuery.status,
    }).then((page) => {
      if (!current) return;
      setIncidents(page);
      setHasLoaded(true);
    }).catch((reason: unknown) => {
      if (current) {
        setLoadError(incidentErrorMessage(reason));
        setHasLoaded(true);
      }
    }).finally(() => {
      if (current) {
        setIsLoading(false);
        historyRequestInFlight.current = false;
      }
    });

    return () => { current = false; };
  }, [historyQuery, loadVersion, requestAuthenticated, serviceId]);

  function refreshHistory() {
    if (historyRequestInFlight.current || historyIsLoading) return;
    historyRequestInFlight.current = true;
    setLoadVersion((version) => version + 1);
  }

  function changeStatus(event: ChangeEvent<HTMLSelectElement>) {
    const status = event.target.value as IncidentFilter;
    setIncidents([]);
    setIsLoading(true);
    setLoadError(null);
    setHistoryQuery((query) => ({ ...query, status, offset: 0 }));
  }

  function changePage(nextOffset: number) {
    setIncidents([]);
    setIsLoading(true);
    setLoadError(null);
    setHistoryQuery((query) => ({ ...query, offset: nextOffset }));
  }

  const canGoNext = queryIsCurrent && incidents.length === pageSize;
  const emptyTitle = historyQuery.status === "all"
    ? "No incidents recorded yet"
    : `No ${historyQuery.status} incidents`;
  const emptyDescription = historyQuery.status === "all"
    ? "Incident history will appear here after an unavailable service check."
    : `No ${historyQuery.status} incidents have been recorded for this service.`;

  return (
    <section className="incidents-section" aria-labelledby="incident-history-title" aria-busy={historyIsLoading}>
      <div className="check-section-heading check-history-heading">
        <div>
          <p className="section-kicker">Monitoring</p>
          <h2 id="incident-history-title">Incident history</h2>
          <p>Incidents are ordered from newest to oldest. Status and timestamps come from the saved incident record.</p>
        </div>
      </div>

      <div className="check-history-toolbar">
        <label className="check-filter">
          <span>Status</span>
          <select
            aria-label="Filter incidents by status"
            value={historyQuery.status}
            disabled={historyIsLoading}
            onChange={changeStatus}
          >
            <option value="all">All incidents</option>
            <option value="open">Open</option>
            <option value="resolved">Resolved</option>
          </select>
        </label>
        <button
          className="inventory-refresh"
          type="button"
          aria-label="Refresh incident history"
          disabled={historyIsLoading}
          onClick={refreshHistory}
        >
          {historyIsLoading && hasLoaded ? "Refreshing..." : "Refresh history"}
        </button>
      </div>

      {historyIsLoading && (
        <p className="check-feedback" role="status" aria-live="polite">
          {hasLoaded ? "Refreshing incident history..." : "Loading incident history..."}
        </p>
      )}
      {queryIsCurrent && loadError && (
        <div className="check-error" role="alert">
          <p>{loadError}</p>
          <button className="button button--secondary" type="button" disabled={historyIsLoading} onClick={refreshHistory}>Retry</button>
        </div>
      )}
      {queryIsCurrent && hasLoaded && !loadError && !historyIsLoading && incidents.length === 0 && historyQuery.offset === 0 && (
        <EmptyState icon="activity" title={emptyTitle} description={emptyDescription} compact />
      )}
      {queryIsCurrent && hasLoaded && !loadError && !historyIsLoading && incidents.length === 0 && historyQuery.offset > 0 && (
        <div className="check-empty-page">
          <p>No additional incidents were returned for this page.</p>
          <button className="button button--secondary" type="button" aria-label="Previous incident history page" onClick={() => changePage(Math.max(0, historyQuery.offset - pageSize))}>Previous</button>
        </div>
      )}
      {queryIsCurrent && incidents.length > 0 && (
        <>
          <div className="incident-list" aria-busy={historyIsLoading}>
            {incidents.map((incident) => <IncidentRecord key={incident.id} incident={incident} />)}
          </div>
          <div className="check-pagination">
            <p>Showing incidents {historyQuery.offset + 1}–{historyQuery.offset + incidents.length}</p>
            <div>
              <button className="button button--secondary" type="button" aria-label="Previous incident history page" disabled={historyQuery.offset === 0 || historyIsLoading} onClick={() => changePage(Math.max(0, historyQuery.offset - pageSize))}>Previous</button>
              {canGoNext && <button className="button button--secondary" type="button" aria-label="Next incident history page" disabled={historyIsLoading} onClick={() => changePage(historyQuery.offset + pageSize)}>Next</button>}
            </div>
          </div>
        </>
      )}
    </section>
  );
}

export default function ServiceSectionPage({ section }: { section: "overview" | "checks" | "incidents" }) {
  if (section === "overview") return <LatestCheck />;
  if (section === "checks") return <ChecksHistory />;
  return <IncidentsHistory />;
}
