import { ResendExpiredError, Tsunagi, WriteOutcomeUnknownError } from "tsunagi-client";

const anki = new Tsunagi({ baseUrl: "http://127.0.0.1:12345" });

// Compiled, never executed. Check guidance at the call site.
async function contract() {
  const cards = await anki.cards.select("id", "question", "queue").take(20);
  const id: number | undefined = cards[0]?.id;
  const question: string | undefined = cards[0]?.question;
  const queue:
    | "new"
    | "learning"
    | "review"
    | "dayLearning"
    | "preview"
    | "suspended"
    | "siblingBuried"
    | "manuallyBuried"
    | undefined = cards[0]?.queue;
  void [id, question, queue];
  // @ts-expect-error Unselected fields are not present.
  cards[0]?.interval;
  // @ts-expect-error Reject typos, rather than accepting arbitrary select strings.
  anki.cards.select("questoin");
  // @ts-expect-error Rows use the client's names, not the wire's.
  anki.cards.select("note_id");
  // @ts-expect-error Numeric filters do not accept strings.
  anki.cards.where("interval", "gte", "30");
  // @ts-expect-error Numeric fields cannot use text operators.
  anki.cards.where("interval", "contains", 30);
  // @ts-expect-error Named values are compared by name.
  anki.cards.where("queue", "eq", -1);
  // @ts-expect-error Named values have no order.
  anki.cards.where("flag", "gt", "red");
  // @ts-expect-error A misspelled value is a compile error.
  anki.cards.where("flag", "eq", "grene");
  // @ts-expect-error in takes a list.
  anki.cards.where("queue", "in", "new");
  anki.cards
    .where("queue", "in", ["siblingBuried", "manuallyBuried"])
    .where("deckName", "startsWith", "Japanese::");
  anki.reviews.where("rating", "eq", null).where("type", "notIn", ["manual", "rescheduled"]);
  // @ts-expect-error null only where the field can be null.
  anki.cards.where("interval", "eq", null);
  anki.cards.where("originalPosition", "eq", null);
  // @ts-expect-error Use a supported sort, not an arbitrary row field.
  anki.cards.orderBy("question");
  anki.cards.orderBy("ease", "desc");
  const ids: number[] = await anki.cards.values("id").take(10);
  const flags: ("none" | "red" | "orange" | "green" | "blue" | "pink" | "turquoise" | "purple")[] =
    await anki.cards.values("flag").take(10);
  // @ts-expect-error Array-valued fields are not single values.
  anki.notes.values("tags");
  void [ids, flags];
  const page = await anki.notes.select("id", "fields").page({ total: true });
  const field: string | undefined = page.items[0]?.fields[0]?.value;
  const index: number | undefined = page.items[0]?.fields[0]?.index;
  const total: number | null = page.total;
  void [field, index, total];
  const suspended: number = await anki.cards.search("deck:Mining").is("suspended").count();
  const dueNotes = await anki.notes.is("due").is("siblingBuried").select("id").take(5);
  void [suspended, dueNotes];
  // @ts-expect-error Decks take no Anki search, so no states.
  anki.decks.is("suspended");
  // @ts-expect-error A state Anki doesn't have.
  anki.cards.is("sleeping");
  // @ts-expect-error The client's names, not Anki's search terms.
  anki.cards.is("learn");
  const word = { deck: "Mining", noteType: "Basic", fields: { Front: "犬" } };
  const saved: boolean = await anki.notes.exists(word);
  const each: boolean[] = await anki.notes.existsMany([word, word]);
  // @ts-expect-error One note answers one boolean, not a list.
  const wrong: boolean[] = await anki.notes.exists(word);
  // @ts-expect-error A list goes to existsMany.
  await anki.notes.exists([word]);
  void [saved, each, wrong];
  const added = await anki.notes.create(word, { ifDuplicate: "skip" });
  if (added.action === "skipped") {
    const saved: number[] = added.duplicateIds;
    void saved;
  } else {
    const cards: number[] | null = added.cards;
    void cards;
  }
  const plain = await anki.notes.create(word, { ifDuplicate: "allow" });
  // @ts-expect-error Only a skip answers an action.
  void plain.action;
  const skippedMany = await anki.notes.createMany([word], { ifDuplicate: "skip" });
  const firstAction: "created" | "skipped" | undefined = skippedMany[0]?.action;
  void firstAction;
  // @ts-expect-error Named values, not any string.
  await anki.notes.create(word, { ifDuplicate: "ignore" });
  // @ts-expect-error Duplicates are decided by ifDuplicate, not on the note.
  await anki.notes.create({ ...word, duplicates: { allow: true } });
  // @ts-expect-error Upsert takes no files.
  await anki.notes.upsert({ ...word, audio: [{ url: "https://example.com/a.mp3" }] });
  const count: number = await anki.reviews.where("cardId", "eq", 1).count();
  const latest = await anki.reviews
    .distinctOn("cardId")
    .orderBy("id", "desc")
    .select("cardId", "rating", "interval")
    .take(10);
  const rating: "again" | "hard" | "good" | "easy" | null | undefined = latest[0]?.rating;
  void [count, rating];
  const memory = await anki.cards.select("memoryState").take(1);
  const stability: number | undefined = memory[0]?.memoryState?.stability;
  void stability;
  const types = await anki.noteTypes.select("name", "fields", "templates").take(10);
  const fieldName: string | undefined = types[0]?.fields[0]?.name;
  const front: string | undefined = types[0]?.templates[0]?.qfmt;
  void [fieldName, front];

  const report = await anki.notes.createMany([], { onError: "collect" });
  for (const item of report.items) {
    if (item.ok) {
      const id: number = item.value.id;
      void id;
    } else {
      const message: string = item.error.message;
      void message;
    }
  }
  const created = await anki.notes.create(
    {
      deck: "Japanese",
      noteType: { id: 1 },
      fields: { Front: "犬" },
      audio: [{ url: "https://example.com/inu.mp3", filename: "inu.mp3", fields: ["Front"] }],
      picture: [{ data: new Uint8Array([1, 2]), filename: "inu.png" }],
      duplicates: { scope: "deck", includeSubdecks: true },
    },
    { cards: true },
  );
  const cardIds: number[] | null = created.cards;
  void cardIds;
  // @ts-expect-error A file is bytes, a URL or a path, not two of them.
  anki.notes.create({ deck: "D", noteType: "B", fields: {}, audio: [{ url: "u", path: "p" }] });
  const failed = await anki.notes.createMany([], { onError: "collect" });
  for (const item of failed.items) {
    if (!item.ok) {
      const code: "duplicate" | "invalidNote" | "invalidAttachment" | "ankiError" = item.error.code;
      void code;
      // @ts-expect-error Answers are read-only.
      item.error.code = "duplicate";
    }
  }
  const checks = await anki.notes.checkMany([{ deck: "D", noteType: "B", fields: { Front: "x" } }]);
  const state:
    | "normal"
    | "empty"
    | "duplicate"
    | "missingCloze"
    | "invalid"
    | "unknown"
    | undefined = checks[0]?.state;
  const one: "normal" | "empty" | "duplicate" | "missingCloze" | "invalid" | "unknown" = (
    await anki.notes.check({ deck: "D", noteType: "B", fields: { Front: "x" } })
  ).state;
  void [state, one];
  const upserted = await anki.notes.upsert({
    deck: "D",
    noteType: "B",
    fields: { Front: "x" },
    fieldRules: { "*": "append" },
  });
  if (upserted.action === "updated") {
    const changed: string[] = upserted.fieldsChanged;
    void changed;
  }
  await anki.notes.delete([1, 2]);
  await anki.cards.setFlag([1], "green");
  // @ts-expect-error Flags are named.
  await anki.cards.setFlag([1], 3);
  await anki.cards.answer([{ cardId: 1, rating: "good" }]);
  const stored = await anki.media.upload({ filename: "a.mp3", data: new Uint8Array() });
  const renamed: boolean = stored.renamed;
  void renamed;

  const watching = await anki.notes
    .search("deck:Mining")
    .select("fields", "tags")
    .watch(
      {
        added: (rows, change) => {
          const id: number | undefined = rows[0]?.id;
          const tags: string[] | undefined = rows[0]?.tags;
          const first: boolean = change.initial;
          void [id, tags, first];
        },
        updated: (rows) => {
          const by: unknown = rows;
          void by;
        },
        removed: (ids, change) => {
          const gone: number[] = ids;
          const app: string | null = change.app;
          void [gone, app];
        },
      },
      { signal: AbortSignal.timeout(1_000) },
    );
  watching.stop();
  await watching.done;
  await anki.tags.watch({
    removed: (names) => {
      const gone: string[] = names;
      void gone;
    },
  });
  // @ts-expect-error An unselected field isn't on a watched row.
  await anki.notes.select("tags").watch({ added: (rows) => rows[0]?.fields });
  // @ts-expect-error Handlers are named: a misspelled one is refused.
  await anki.notes.watch({ add: () => {} });
  // @ts-expect-error An ordered query can't be watched.
  await anki.notes.orderBy("created").watch({});
  // Opening windows in Anki: each resolves with nothing.
  const opened: void = await anki.cards
    .search("deck:Mining")
    .is("suspended")
    .select("id")
    .openBrowser();
  void opened;
  await anki.notes.openBrowser();
  // @ts-expect-error where() can't be shown in Anki's Browser, which takes only search() and is().
  await anki.cards.where("interval", "gt", 3).openBrowser();
  // @ts-expect-error orderBy() can't be shown in Anki's Browser.
  await anki.notes.orderBy("created").openBrowser();
  // @ts-expect-error The Browser shows cards and notes.
  await anki.decks.openBrowser();
  await anki.notes.openEditor(1);
  await anki.notes.openAdd({
    deck: { id: 1 },
    noteType: "Basic",
    fields: { Front: "犬" },
    picture: [{ path: "C:/shot.png" }],
  });
  // @ts-expect-error Duplicates are the user's to decide in Add Cards.
  await anki.notes.openAdd({ deck: "D", noteType: "B", fields: {}, duplicates: { scope: "deck" } });
  await anki.decks.openOverview("Japanese");
  await anki.decks.openReview({ id: 1 });
  // @ts-expect-error Nor one with distinctOn.
  await anki.reviews.distinctOn("cardId").watch({});
  // @ts-expect-error Nor bare values.
  await anki.cards.values("id").watch({});
  // @ts-expect-error Tsunagi sends no events for media.
  await anki.media.watch({ added: () => {} });
  const changes = await anki.notes.onChange(async () => {
    await anki.notes.take(20);
  });
  changes.stop();
  // @ts-expect-error onChange is on the resource, not on a query: it doesn't follow a search.
  anki.notes.search("deck:Mining").onChange(() => {});
  // @ts-expect-error No events for deck presets.
  anki.deckPresets.onChange(() => {});
  await anki.cards.onAnswered((answer) => {
    const rating: "again" | "hard" | "good" | "easy" = answer.rating;
    const stability: number | undefined = answer.memoryState?.stability;
    const by: "ui" | "api" | null = answer.by;
    void [rating, stability, by];
  });
  await anki.collection.onSync({ finished: () => {} });
  // @ts-expect-error Handlers are named.
  await anki.collection.onSync({ done: () => {} });
  await anki.decks.onCounts((counts) => {
    const due: number | undefined = counts[0]?.reviewCount;
    void due;
  });
  // @ts-expect-error Counts are a decks thing.
  anki.cards.onCounts(() => {});
  const accessChanges = await anki.onAccessChange((access) => {
    const role: string = access.caller.role;
    void role;
  });
  await accessChanges.done;
  const raw = await anki.raw.request("GET", "/v1/capabilities");
  // @ts-expect-error Raw JSON requires checking/decoding.
  raw.data.operations;
  // Typed raw: the route names the operation; parameters, body and answers in wire names.
  const rawPage = await anki.raw.request("GET /v1/cards", {
    query: { search: "is:due", select: "id,note_id", limit: 50, where: ["interval gte 30"] },
  });
  const noteId: number | undefined = rawPage.data.items[0]?.note_id;
  const cursor: string | null | undefined = rawPage.data.next_cursor;
  void [noteId, cursor];
  await anki.raw.request("PATCH /v1/notes/{id}", {
    path: { id: 1 },
    body: { fields: { Front: "犬" } },
    idempotencyKey: "patch-1",
  });
  await anki.raw.request("PUT /v1/note-types/{note_type_id}/fields:order", {
    path: { note_type_id: 1 },
    body: { order: ["Back", "Front"] },
  });
  // @ts-expect-error A misspelled body key is refused.
  await anki.raw.request("PATCH /v1/notes/{id}", {
    path: { id: 1 },
    body: { feilds: { Front: "犬" } },
  });
  // @ts-expect-error A route's path parameters are required.
  await anki.raw.request("PATCH /v1/notes/{id}", { body: { tags: [] } });
  // @ts-expect-error Query parameters are typed.
  await anki.raw.request("GET /v1/cards", { query: { limit: "50" } });
  // @ts-expect-error A read takes no idempotency key.
  await anki.raw.request("GET /v1/cards", { idempotencyKey: "read" });
  // @ts-expect-error Only the API's routes.
  await anki.raw.request("GET /v1/nothing");
  const rawCreated = await anki.raw.request("POST /v1/notes", {
    body: { deck_name: "Default", note_type_name: "Basic", fields: { Front: "a", Back: "b" } },
  });
  // @ts-expect-error Answers keep wire names.
  rawCreated.data.noteIds;
  const job = await anki.raw.request("POST /v1/collection:sync");
  if (job.status === 202) {
    const jobId: string = job.data.job_id;
    void jobId;
  }
  await anki.collection.sync({ idempotencyKey: "sync-operation" });
  const keyedWrite = { idempotencyKey: "note-operation", timeoutMs: 1_000 };
  await anki.collection.startSync(keyedWrite);
  const health = await anki.health();
  const state2: "ready" | "syncing" | "closed" | "busy" = health.collection.state;
  void state2;
  const access = await anki.access();
  const role: string = access.caller.role;
  const thisComputer: boolean = access.caller.thisComputer;
  const permitted: boolean = access.can(anki.notes.create);
  const decision = access.check(anki.notes.update);
  if (!decision.allowed) {
    const explanation: string = decision.reason;
    void explanation;
  }
  void [role, thisComputer, permitted];
  // @ts-expect-error Access checks take a method or a query, not a name.
  access.can("notes.create");
  // @ts-expect-error Reports are immutable snapshots.
  access.caller.role = "Everything";
  const due = anki.cards.search("is:due").select("id");
  const queryDecision = await due.checkAccess();
  const batch = access.checkMany({
    due,
    create: anki.notes.create,
    sync: anki.collection.sync,
    suspend: anki.cards.suspend,
  });
  const allowed: boolean = batch.checks.create.allowed;
  void [queryDecision, allowed];
  // @ts-expect-error Named results retain the requested keys.
  batch.checks.missing;
  // @ts-expect-error Arbitrary functions are not operation references.
  access.check(async () => {});
  // @ts-expect-error Promises are already executing, rather than checkable targets.
  access.check(Promise.resolve([]));
  // @ts-expect-error Bulk checks accept query/method references, not scope strings.
  access.checkMany({ create: "notes.create" });
}
void contract;

// narrow(): some elements of a list, some parts of each (packages/spec/behavior.md, Narrowing a list).
async function narrowing() {
  const mapped = ["Word", "Reading"];
  const vocab = await anki.notes
    .search("note:Kiku")
    .select("id", "fields")
    .narrow("fields", (f) => f.where("name", "in", mapped))
    .take(10);
  const whole: { name: string; value: string; index: number }[] | undefined = vocab[0]?.fields;
  const id: number | undefined = vocab[0]?.id;
  // @ts-expect-error Whole elements have no text: only narrow's select names it.
  vocab[0]?.fields[0]?.text;
  const plain = await anki.notes
    .select("id", "fields")
    .narrow("fields", (f) => f.where("name", "eq", "Word").select("name", "text"))
    .take(10);
  const text: string | undefined = plain[0]?.fields[0]?.text;
  // @ts-expect-error Parts not selected are not there.
  plain[0]?.fields[0]?.value;
  const cards = await anki.cards.narrow("fields", (f) => f.select("value")).take(1); // every field, whole rows
  const value: string | undefined = cards[0]?.fields[0]?.value;
  const interval: number | undefined = cards[0]?.interval;
  const templates = await anki.noteTypes
    .select("id", "templates")
    .narrow("templates", (t) => t.where("name", "eq", "Recognition").select("name", "index"))
    .take(1);
  const index: number | undefined = templates[0]?.templates[0]?.index;
  void [whole, id, text, value, interval, index];
  await anki.notes
    .select("id", "fields")
    .narrow("fields", (f) => f.where("name", "in", []))
    .watch({});
  // @ts-expect-error The list must be in the rows.
  anki.notes.select("id").narrow("fields", (f) => f);
  // @ts-expect-error Only lists of objects narrow: tags are strings.
  anki.notes.narrow("tags", (f) => f);
  // @ts-expect-error Elements are kept by eq or in only.
  anki.notes.narrow("fields", (f) => f.where("value", "contains", "犬"));
  // @ts-expect-error One where: the server keeps elements by one key.
  anki.notes.narrow("fields", (f) => f.where("name", "eq", "Word").where("index", "eq", 0));
  // @ts-expect-error A misspelled key is a compile error.
  anki.notes.narrow("fields", (f) => f.where("nmae", "eq", "Word"));
  // @ts-expect-error A key's values have its type.
  anki.notes.narrow("fields", (f) => f.where("index", "in", ["0"]));
  // @ts-expect-error A misspelled part is a compile error.
  anki.notes.narrow("fields", (f) => f.select("txet"));
  // @ts-expect-error Keys hold text or whole numbers, not true/false.
  anki.noteTypes.narrow("fields", (f) => f.where("sticky", "eq", true));
}
void narrowing;

// Resending (6.143) and watching an app's own copy (6.144).
async function resending() {
  const note = { deck: "Default", noteType: "Basic", fields: { Front: "a" } };
  await anki.notes.create(note, { resendIfUnknown: true });
  await anki.cards.suspend([1], { resendIfUnknown: true });
  await anki.raw.request("POST /v1/cards:suspend", {
    body: { card_ids: [1] },
    resendIfUnknown: true,
  });
  // @ts-expect-error resendIfUnknown is true or false.
  await anki.notes.create(note, { resendIfUnknown: "yes" });
  try {
    await anki.notes.create(note);
  } catch (error) {
    if (error instanceof WriteOutcomeUnknownError) {
      const until: Date | undefined = error.resendableUntil;
      await error.retry();
      void until;
    }
    if (error instanceof ResendExpiredError) {
      const why: "window" | "session" = error.why;
      void why;
    }
  }
  await anki.notes.select("id", "fields").watch({
    added: async (rows) => {
      await Promise.resolve(rows);
    },
    status: (state) => {
      const known: "live" | "reconnecting" = state;
      void known;
    },
  });
  // @ts-expect-error status names the watch's link to Anki only.
  await anki.notes.select("id").watch({ status: (state: "syncing") => state });
}
void resending;
