import { Tsunagi, AuthenticationError, PermissionError } from "../src/index.js";
import type { CreatedNote, NoteInput } from "../src/index.js";

export async function createNoteWithAccessGuidance(
  anki: Tsunagi,
  input: NoteInput,
  showMessage: (message: string) => void,
): Promise<CreatedNote | undefined> {
  try {
    const access = await anki.access();
    showMessage(`${access.caller.name}: ${access.caller.role}`);
    const creation = access.check(anki.notes.create);
    if (!creation.allowed) {
      showMessage(creation.reason);
      return;
    }
    return await anki.notes.create(input);
  } catch (error) {
    if (error instanceof AuthenticationError) {
      showMessage(
        error.detail ?? "Check the API key or the applicable No key role in Tsunagi settings.",
      );
      return;
    }
    if (error instanceof PermissionError) {
      showMessage(
        error.detail ?? "This app cannot perform that request. Check its role in Tsunagi settings.",
      );
      return;
    }
    throw error;
  }
}

export async function checkScreenAccess(anki: Tsunagi, signal?: AbortSignal) {
  const due = anki.cards.search("is:due").select("id", "question");
  const access = await anki.access({ signal });
  const checks = access.checkMany({
    dueCards: due,
    addNote: anki.notes.create,
    sync: anki.collection.sync,
  });
  return { due, checks };
}
