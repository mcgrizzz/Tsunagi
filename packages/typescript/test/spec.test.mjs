// Runs the shared conformance cases (packages/spec/cases) against this client.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { setImmediate as tick } from "node:timers/promises";
import {
  Tsunagi,
  AuthenticationError,
  HttpError,
  ItemRejectedError,
  JobFailedError,
  PartialWriteError,
  PermissionError,
  ProfileChangedError,
  ProtocolError,
  ResendExpiredError,
  WriteOutcomeUnknownError,
} from "../dist/index.js";

const folder = new URL("../../spec/cases/", import.meta.url);
execFileSync("python3", [fileURLToPath(new URL("source/build.py", folder)), "--check"], {
  stdio: "inherit",
});
const files = readdirSync(folder)
  .filter((name) => name.endsWith(".json"))
  .sort();
const base = "http://127.0.0.1:7777/";

// A lookup typo must fail the test even when the case expects a TypeError from the client.
function invoke(owner, method, args) {
  assert.equal(typeof owner?.[method], "function", `Unknown client method ${method}`);
  return owner[method](...args);
}

/**
 * Arguments as this client takes them: {"$bytes": base64} is a Uint8Array,
 * {"$steps": [[method, ...args]]} a function making those calls (narrow's step).
 */
function argument(value) {
  if (Array.isArray(value)) return value.map(argument);
  if (value && typeof value === "object") {
    if (Object.keys(value).length === 1 && "$bytes" in value)
      return Uint8Array.from(Buffer.from(value.$bytes, "base64"));
    if (Object.keys(value).length === 1 && "$steps" in value) {
      return (start) =>
        value.$steps.reduce((at, [method, ...args]) => invoke(at, method, argument(args)), start);
    }
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, argument(item)]));
  }
  return value;
}

function kind(error) {
  if (error instanceof TypeError || error instanceof RangeError) return "argument";
  if (error instanceof AuthenticationError) return "authentication";
  if (error instanceof PermissionError) return "permission";
  if (error instanceof HttpError) return "http";
  if (error instanceof WriteOutcomeUnknownError) return "outcomeUnknown";
  if (error instanceof ResendExpiredError) return "resendExpired";
  if (error instanceof ProfileChangedError) return "profileChanged";
  if (error instanceof ItemRejectedError) return "itemRejected";
  if (error instanceof PartialWriteError) return "partialWrite";
  if (error instanceof JobFailedError) return "jobFailed";
  if (error instanceof ProtocolError) return "protocol";
  throw error;
}

async function run(anki, call) {
  if (call.query) {
    let query = anki[call.query];
    for (const [method, ...args] of call.steps) query = invoke(query, method, argument(args));
    const [runner, options = {}] = call.run;
    if (runner === "take") return query.take(options);
    if (runner === "count") return query.count();
    if (runner === "openBrowser") return query.openBrowser(options);
    if (runner === "page") {
      const page = await query.page(options);
      return { items: page.items, hasMore: page.hasMore, total: page.total };
    }
    if (runner === "pages") {
      const items = [];
      for (let page = await query.page(options); page; page = await page.next())
        items.push(...page.items);
      return items;
    }
    throw new Error(`Unknown runner ${runner}`);
  }
  const path = call.method.split(".");
  const owner = path.slice(0, -1).reduce((object, key) => object?.[key], anki);
  return invoke(owner, path.at(-1), argument(call.args));
}

function checkRequest(expected, url, init) {
  if ("key" in expected) assert.equal(init.headers.get("X-Api-Key"), expected.key);
  const actual = new URL(url);
  assert.equal(init.method, expected.method);
  assert.equal(actual.origin, new URL(base).origin);
  assert.equal(actual.pathname, expected.path);
  assert.equal(actual.hash, "");
  const query = {};
  for (const key of new Set(actual.searchParams.keys())) {
    const values = actual.searchParams.getAll(key);
    const repeated = Array.isArray(expected.query?.[key]);
    if (!repeated) assert.equal(values.length, 1, `Unexpected repeated parameter ${key}`);
    query[key] = repeated ? values : values[0];
  }
  assert.deepEqual(query, expected.query ?? {});
  if ("body" in expected) assert.deepEqual(JSON.parse(init.body), expected.body);
  else assert.equal(init.body, undefined);
  const key = init.headers.get("Idempotency-Key");
  if (expected.keyed === true) assert.ok(key);
  else assert.equal(key, expected.keyed || null);
  assert.equal(init.headers.get("If-Session"), expected.ifSession ?? null);
}

const respond = ({ status, body, text, headers = {} }) =>
  text !== undefined
    ? new Response(text, { status, headers })
    : new Response(JSON.stringify(body), {
        status,
        headers: { "content-type": "application/json", ...headers },
      });

function outcomeOf(spec, promise) {
  return promise.then(
    (result) => ({ result }),
    (error) => ({
      error: Object.assign(
        { kind: kind(error) },
        ...Object.keys(spec.error ?? {})
          .filter((key) => key !== "kind")
          .map((key) => ({ [key]: error[key] })),
      ),
    }),
  );
}
function compare(spec, outcome) {
  if ("error" in spec) assert.deepEqual(outcome, { error: spec.error });
  else {
    assert.ok("result" in outcome, `Expected success, got ${JSON.stringify(outcome)}`);
    assert.deepEqual(JSON.parse(JSON.stringify(project(outcome.result) ?? null)), spec.result);
  }
}
/** An access snapshot is compared as its caller's role, a raw answer as its status and data (cases/README.md). */
function project(value) {
  if (value && typeof value === "object" && "capabilities" in value && "caller" in value)
    return { role: value.caller.role };
  if (value && typeof value === "object" && value.headers instanceof Headers)
    return { status: value.status, data: value.data };
  if (Array.isArray(value)) return value.map(project);
  return value;
}

async function runExchanges(spec) {
  const requests = [];
  const anki = new Tsunagi({
    baseUrl: base,
    ...spec.client,
    fetch: async (url, init) => {
      const exchange = spec.exchanges[requests.length];
      requests.push({ url, init });
      if (!exchange) throw new Error(`Unexpected request ${init.method} ${url}`);
      return respond(exchange.response);
    },
  });
  const outcome = await outcomeOf(spec, run(anki, spec.call));
  // Inside fetch a client can convert a failed assertion into an expected transport error.
  assert.equal(requests.length, spec.exchanges.length, "unexpected number of requests");
  requests.forEach(({ url, init }, i) => checkRequest(spec.exchanges[i].request, url, init));
  compare(spec, outcome);
}

async function runScript(spec, t) {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const settle = async () => {
    for (let i = 0; i < 200; i++) await tick();
  };
  const pending = [];
  let stream = null;
  let key = "k1";
  const anki = new Tsunagi({
    baseUrl: base,
    apiKey: () => key,
    ...spec.client,
    fetch: (url, init) =>
      new Promise((resolve, reject) => {
        const entry = { url, init, resolve };
        pending.push(entry);
        init.signal?.addEventListener(
          "abort",
          () => {
            const at = pending.indexOf(entry);
            if (at !== -1) pending.splice(at, 1);
            reject(init.signal.reason);
          },
          { once: true },
        );
      }),
  });
  const calls = Object.create(null);
  const heard = Object.create(null);
  const settled = new Set();
  try {
    for (const step of spec.script) {
      await settle();
      if (step.call) {
        let args = argument(step.call.args ?? []);
        if (step.listener) {
          const record = (heard[step.listener] = []);
          // watch and onSync take named handlers, recorded as [name, ...arguments]; others one function.
          const named = {
            watch: ["added", "updated", "removed", "status"],
            onSync: ["started", "finished"],
          }[step.call.method.split(".").at(-1)];
          const listener = named
            ? Object.fromEntries(
                named
                  .map((name) => [name, (...values) => record.push([name, ...values])])
                  .concat([["error", (error) => record.push(["error", kind(error)])]]),
              )
            : (...values) =>
                record.push(values.length > 1 ? values.map(project) : (project(values[0]) ?? null));
          args = [listener, ...args];
        }
        let root = anki;
        if (step.call.query) {
          root = { query: anki[step.call.query] };
          for (const [method, ...rest] of step.call.steps ?? [])
            root.query = invoke(root.query, method, argument(rest));
        }
        const path = (step.call.query ? "query." : "") + step.call.method;
        const owner = path
          .split(".")
          .slice(0, -1)
          .reduce((object, name) => object?.[name], root);
        const method = path.split(".").at(-1);
        let value;
        try {
          value = invoke(owner, method, args);
        } catch (error) {
          value = Promise.reject(error);
        }
        if (value instanceof Promise) value.catch(() => {}); // Checked at settle or script end.
        calls[step.as] = value;
      } else if (step.expect) {
        const at = pending.findIndex(
          (entry) =>
            entry.init.method === step.expect.method &&
            new URL(entry.url).pathname === new URL(step.expect.path.slice(1), base).pathname,
        );
        assert.notEqual(
          at,
          -1,
          `expected ${step.expect.method} ${step.expect.path}; pending: ${pending.map((entry) => entry.url)}`,
        );
        const [entry] = pending.splice(at, 1);
        checkRequest(step.expect, entry.url, entry.init);
        if (step.stream) {
          const body = new ReadableStream({
            start: (controller) => {
              stream = controller;
            },
          });
          // As a real fetch does: aborting the request fails its body.
          const controller = stream;
          entry.init.signal?.addEventListener(
            "abort",
            () => {
              try {
                controller.error(entry.init.signal.reason);
              } catch {
                /* already closed */
              }
              if (stream === controller) stream = null;
            },
            { once: true },
          );
          entry.resolve(
            new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } }),
          );
        } else entry.resolve(respond(step.response));
      } else if (step.send) {
        for (const message of step.send) {
          const text =
            message.comment !== undefined
              ? `: ${message.comment}\n\n`
              : `event: ${message.event}\ndata: ${JSON.stringify(message.data ?? {})}\n\n`;
          stream.enqueue(new TextEncoder().encode(text));
        }
      } else if (step.end) {
        stream.close();
        stream = null;
      } else if (step.retry) {
        // The call's outcome-unknown error, sent again.
        const value = calls[step.retry].then(
          () => {
            throw new Error(`${step.retry} succeeded`);
          },
          (error) => error.retry(),
        );
        value.catch(() => {});
        calls[step.as] = value;
      } else if (step.wait) {
        t.mock.timers.tick(step.wait);
      } else if (step.quiet) {
        assert.deepEqual(
          pending.map((entry) => `${entry.init.method} ${entry.url}`),
          [],
        );
      } else if (step.settle) {
        settled.add(step.settle);
        const call = calls[step.settle];
        const outcome = await outcomeOf(step, step.done ? (await call).done : call);
        if (step.ok)
          assert.ok(!("error" in outcome), `${step.settle} failed: ${JSON.stringify(outcome)}`);
        else compare(step, outcome);
      } else if (step.heard) {
        assert.deepEqual(heard[step.heard], step.calls);
        heard[step.heard].length = 0;
      } else if (step.setKey) {
        key = step.setKey;
      } else if (step.close) {
        anki.close();
      } else if (step.stop) {
        (await calls[step.stop]).stop();
      } else throw new Error(`Unknown step ${JSON.stringify(step)}`);
    }
    await settle();
    assert.deepEqual(
      pending.map((entry) => `${entry.init.method} ${entry.url}`),
      [],
      "requests the script didn't expect",
    );
    // An empty "heard" can also mean that subscribing failed. Check startup, not .done.
    for (const [name, call] of Object.entries(calls)) {
      if (!settled.has(name)) await call;
    }
  } finally {
    anki.close();
    stream?.close();
  }
}

for (const file of files) {
  const { cases } = JSON.parse(readFileSync(new URL(file, folder), "utf8"));
  for (const spec of cases) {
    test(`${file}: ${spec.name}`, (t) => (spec.script ? runScript(spec, t) : runExchanges(spec)));
  }
}

test("runner: an error cannot satisfy an expected void result", async () => {
  await assert.rejects(
    runExchanges({
      call: { method: "health", args: [] },
      exchanges: [
        {
          request: { method: "GET", path: "/v1/health" },
          response: { status: 403, body: { detail: "denied" } },
        },
      ],
      result: null,
    }),
    /Expected success/,
  );
});

test("runner: a misspelled method cannot satisfy an argument error", async () => {
  await assert.rejects(
    runExchanges({
      call: { method: "raw.requset", args: [] },
      exchanges: [],
      error: { kind: "argument" },
    }),
    /Unknown client method/,
  );
});

test("runner: an uncertain write still has to send the expected body", async () => {
  await assert.rejects(
    runExchanges({
      call: { method: "raw.request", args: ["POST", "/v1/notes", { body: [] }] },
      exchanges: [
        {
          request: { method: "POST", path: "/v1/notes", body: [{ unexpected: true }] },
          response: { status: 503, body: { detail: "busy" } },
        },
      ],
      error: { kind: "outcomeUnknown" },
    }),
    { code: "ERR_ASSERTION", actual: [], expected: [{ unexpected: true }] },
  );
});

test("runner: a misspelled listener cannot pass by hearing nothing", async (t) => {
  await assert.rejects(
    runScript(
      {
        script: [
          { call: { method: "onAccessChang" }, as: "sub", listener: "changes" },
          { heard: "changes", calls: [] },
        ],
      },
      t,
    ),
    /Unknown client method/,
  );
});

test("runner: hearing nothing cannot hide a rejected subscription", async (t) => {
  await assert.rejects(
    runScript(
      {
        script: [
          { call: { method: "onAccessChange" }, as: "sub", listener: "changes" },
          {
            expect: { method: "GET", path: "/v1/events", query: { types: "access.changed" } },
            response: { status: 401, body: { detail: "unknown key" } },
          },
          { heard: "changes", calls: [] },
        ],
      },
      t,
    ),
    AuthenticationError,
  );
});
