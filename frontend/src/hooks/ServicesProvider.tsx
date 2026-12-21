import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Outlet } from "react-router";
import { useAuth } from "./AuthProvider";
import {
  createService,
  deleteService,
  getServices,
  serviceErrorMessage,
  updateService,
} from "../services/serviceApi";
import type { CreateServiceInput, Service, UpdateServiceInput } from "../types/service";

export type ServicesState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; services: Service[] };

type ServicesContextValue = {
  state: ServicesState;
  refresh: () => void;
  create: (input: CreateServiceInput) => Promise<Service>;
  update: (serviceId: number, input: UpdateServiceInput) => Promise<Service>;
  remove: (serviceId: number) => Promise<void>;
};

const ServicesContext = createContext<ServicesContextValue | null>(null);

function upsertService(services: Service[], updated: Service): Service[] {
  const servicesById = new Map<number, Service>(
    services.map((service): [number, Service] => [service.id, service]),
  );
  servicesById.set(updated.id, updated);
  return [...servicesById.values()];
}

export function ServicesProvider() {
  const { requestAuthenticated } = useAuth();
  const [state, setState] = useState<ServicesState>({ status: "loading" });
  const [loadVersion, setLoadVersion] = useState(0);
  const dataRevision = useRef(0);
  const requestInFlight = useRef(false);
  const inventoryRequest = useRef<Promise<Service[]> | null>(null);
  const servicesSnapshot = useRef<Service[] | null>(null);
  const hasCompleteSnapshot = useRef(false);

  useEffect(() => {
    let current = true;
    requestInFlight.current = true;
    const startingRevision = dataRevision.current;
    setState({ status: "loading" });
    const request = getServices(requestAuthenticated);
    inventoryRequest.current = request;
    request.then((services) => {
      if (current && startingRevision === dataRevision.current) {
        servicesSnapshot.current = services;
        hasCompleteSnapshot.current = true;
        setState({ status: "ready", services });
      }
    }).catch((error: unknown) => {
      if (current && startingRevision === dataRevision.current) {
        setState({ status: "error", message: serviceErrorMessage(error, "load") });
      }
    }).finally(() => {
      if (inventoryRequest.current === request) inventoryRequest.current = null;
      if (current) requestInFlight.current = false;
    });
    return () => { current = false; };
  }, [requestAuthenticated, loadVersion]);

  const ensureSnapshot = useCallback(async () => {
    if (hasCompleteSnapshot.current) return;

    const pendingRequest = inventoryRequest.current;
    if (pendingRequest) {
      try {
        await pendingRequest;
      } catch {
        // A successful mutation can still be shown if the inventory read failed.
      }
    }
  }, []);

  const refresh = useCallback(() => {
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    setLoadVersion((version) => version + 1);
  }, []);

  const create = useCallback(async (input: CreateServiceInput) => {
    const created = await createService(requestAuthenticated, input);
    await ensureSnapshot();
    dataRevision.current += 1;
    const previousServices = servicesSnapshot.current ?? [];
    const services = upsertService(previousServices, created);
    servicesSnapshot.current = services;
    setState({ status: "ready", services });
    return created;
  }, [ensureSnapshot, requestAuthenticated]);

  const update = useCallback(async (serviceId: number, input: UpdateServiceInput) => {
    const updated = await updateService(requestAuthenticated, serviceId, input);
    await ensureSnapshot();
    dataRevision.current += 1;
    const previousServices = servicesSnapshot.current ?? [];
    const services = upsertService(previousServices, updated);
    servicesSnapshot.current = services;
    setState({ status: "ready", services });
    return updated;
  }, [ensureSnapshot, requestAuthenticated]);

  const remove = useCallback(async (serviceId: number) => {
    await deleteService(requestAuthenticated, serviceId);
    await ensureSnapshot();
    dataRevision.current += 1;
    const services = (servicesSnapshot.current ?? []).filter((service) => service.id !== serviceId);
    servicesSnapshot.current = services;
    setState({ status: "ready", services });
  }, [ensureSnapshot, requestAuthenticated]);

  const value = useMemo(() => ({ state, refresh, create, update, remove }), [state, refresh, create, update, remove]);
  return <ServicesContext.Provider value={value}><Outlet /></ServicesContext.Provider>;
}

export function useServices() {
  const context = useContext(ServicesContext);
  if (!context) throw new Error("useServices must be used within ServicesProvider.");
  return context;
}
