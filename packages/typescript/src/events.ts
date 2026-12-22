import { decodeAs, object } from "./decode.js";
import { AuthenticationError, PermissionError, ProtocolError } from "./errors.js";
import { events } from "./generated.js";
import type { Transport } from "./transport.js";

export interface Need {
  readonly resources?: readonly string[];
  readonly types?: readonly string[];
  readonly select?: Readonly<Record<string, readonly string[]>>;
}

function selects(query: URLSearchParams): Map<string, string[]> {
  return new Map(
    query.getAll("select").map((value) => {
      const [resource, columns] = value.split(":") as [string, string];
      return [resource, columns.split(",")];
    }),
  );
}

export type Signal =
  | { readonly kind: "ready"; readonly resources: readonly string[]; readonly profile: string }
  | {
      readonly kind: "message";
      readonly event: string;
      readonly message: Readonly<Record<string, unknown>>;
    }
  | { readonly kind: "gap" }
  | { readonly kind: "accessChanged" }
  | { readonly kind: "down"; readonly error: unknown; readonly deliberate: boolean };

export interface Listener {
  readonly need: Need;
  hear(signal: Signal): void;
  end(error: unknown): void;
}

interface Frame {
  event: string;
  data: unknown;
}

async function* frames(
  body: ReadableStream<Uint8Array>,
  activity: () => void,
): AsyncGenerator<Frame> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) return;
      activity();
      buffer += decoder.decode(value, { stream: true });
      let end: number;
      while ((end = buffer.indexOf("\n\n")) !== -1) {
        const block = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        let event: string | null = null;
        let data: unknown = null;
        for (const line of block.split("\n")) {
          if (line.startsWith("event: ")) event = line.slice(7);
          else if (line.startsWith("data: ")) {
            try {
              data = JSON.parse(line.slice(6));
            } catch {
              throw new ProtocolError("Invalid JSON in event stream");
            }
          }
        }
        if (event !== null) yield { event, data };
      }
    }
  } finally {
    reader.releaseLock();
  }
}

const FIRST_DELAY = 1_000;
const LONGEST_DELAY = 30_000;

export class EventConnection {
  private readonly listeners = new Set<Listener>();
  private carrying = "";
  private current: AbortController | null = null;
  private running: Promise<void> | null = null;
  private wake: (() => void) | null = null;
  private closed = false;
  private soon = false;
  up = false;
  resources: readonly string[] = [];
  profile = "";

  constructor(private readonly transport: Transport) {}

  carries(need: Need): boolean {
    const query = new URLSearchParams(this.carrying);
    const resources = query.get("resources")?.split(",") ?? [];
    const types = query.get("types")?.split(",") ?? [];
    const columns = selects(query);
    return (
      this.up &&
      (need.resources ?? []).every((resource) => resources.includes(resource)) &&
      (need.types ?? []).every((type) => types.includes(type)) &&
      Object.entries(need.select ?? {}).every(([resource, wanted]) =>
        wanted.every((column) => columns.get(resource)?.includes(column)),
      )
    );
  }

  join(listener: Listener): () => void {
    if (this.closed) throw new TypeError("This client is closed");
    this.listeners.add(listener);
    this.update();
    return () => {
      if (this.listeners.delete(listener)) this.update();
    };
  }

  reconnect(): void {
    this.soon = true;
    this.current?.abort();
  }

  close(): void {
    this.closed = true;
    this.listeners.clear();
    this.update();
  }

  private query(): URLSearchParams {
    const resources = new Set<string>();
    const types = new Set<string>();
    const columns = new Map<string, Set<string>>();
    for (const { need } of this.listeners) {
      need.resources?.forEach((resource) => resources.add(resource));
      need.types?.forEach((type) => types.add(type));
      for (const [resource, wanted] of Object.entries(need.select ?? {})) {
        if (!columns.has(resource)) columns.set(resource, new Set());
        wanted.forEach((column) => columns.get(resource)!.add(column));
      }
    }
    const query = new URLSearchParams();
    if (resources.size) {
      query.set("resources", [...resources].sort().join(","));
      query.set("types", ["change", ...[...types].sort()].join(","));
      for (const resource of [...columns.keys()].sort()) {
        query.append("select", `${resource}:${[...columns.get(resource)!].sort().join(",")}`);
      }
    } else {
      query.set("types", types.size ? [...types].sort().join(",") : "access.changed");
    }
    return query;
  }

  private update(): void {
    if (!this.listeners.size) {
      this.carrying = "";
      this.current?.abort();
      this.wake?.();
      return;
    }
    const wanted = this.query().toString();
    if (wanted === this.carrying) return;
    this.carrying = wanted;
    this.up = false;
    if (this.running) {
      this.current?.abort();
      this.wake?.();
    } else
      this.running = this.run().finally(() => {
        this.running = null;
        this.carrying = "";
        if (this.listeners.size) this.update();
      });
  }

  private tell(signal: Signal): void {
    for (const listener of [...this.listeners]) listener.hear(signal);
  }

  private async run(): Promise<void> {
    let delay = FIRST_DELAY;
    while (this.listeners.size && !this.closed) {
      const connection = (this.current = new AbortController());
      const query = new URLSearchParams(this.carrying);
      let heartbeat = 15_000;
      let timer: ReturnType<typeof setTimeout> | undefined;
      const activity = () => {
        clearTimeout(timer);
        timer = setTimeout(() => connection.abort(new Error("No heartbeat")), heartbeat * 3);
      };
      let error: unknown = new Error("The event stream ended");
      let now = false;
      try {
        const body = await this.transport.stream("/v1/events", query, connection.signal);
        activity();
        for await (const frame of frames(body, activity)) {
          const data = object(frame.data);
          if (data.type !== frame.event && !(frame.event === "close" && data.type === undefined))
            throw new ProtocolError("Event name and data type disagree");
          if (frame.event === "ready") {
            const ready = decodeAs(events.ready.schema, data);
            if (ready.heartbeatMs > 0) heartbeat = ready.heartbeatMs;
            activity();
            delay = FIRST_DELAY;
            this.up = true;
            this.resources = ready.resources;
            this.profile = ready.profile;
            this.tell({ kind: "ready", resources: ready.resources, profile: ready.profile });
          } else if (frame.event === "access.changed") {
            decodeAs(events["access.changed"].schema, data);
            this.tell({ kind: "accessChanged" });
          } else if (frame.event === "gap") {
            decodeAs(events.gap.schema, data);
            this.tell({ kind: "gap" });
          } else if (frame.event === "close") {
            const { reason } = decodeAs(events.close.schema, data);
            error = new Error(`The event stream closed (${reason})`);
            now = reason === "auth";
            break;
          } else {
            this.tell({ kind: "message", event: frame.event, message: data });
          }
        }
      } catch (caught) {
        if (caught instanceof AuthenticationError || caught instanceof ProtocolError) {
          this.up = false;
          const ended = [...this.listeners];
          this.listeners.clear();
          for (const listener of ended) listener.end(caught);
          continue;
        } else if (caught instanceof PermissionError) {
          for (const listener of [...this.listeners]) {
            if (listener.need.resources?.length || listener.need.types?.length) {
              this.listeners.delete(listener);
              listener.end(caught);
            }
          }
          this.carrying = this.listeners.size ? this.query().toString() : "";
          now = true;
        }
        error = caught;
      } finally {
        clearTimeout(timer);
        connection.abort();
      }
      this.up = false;
      if (!this.listeners.size || this.closed) return;
      if (query.toString() !== this.carrying || this.soon) now = true;
      const deliberate = this.soon || query.toString() !== this.carrying;
      this.soon = false;
      this.tell({ kind: "down", error, deliberate });
      if (!now) {
        const wait = delay;
        delay = Math.min(delay * 2, LONGEST_DELAY);
        await new Promise<void>((resolve) => {
          const timeout = setTimeout(resolve, wait);
          this.wake = () => {
            clearTimeout(timeout);
            resolve();
          };
        });
        this.wake = null;
      }
    }
  }
}
