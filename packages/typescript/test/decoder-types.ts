import type { Health } from "tsunagi-client";
import { decodeAs } from "../src/decode.js";

declare const payload: unknown;
declare function showHealth(value: Health): void;

showHealth(decodeAs("Health", payload));
// @ts-expect-error The selected schema determines the result, even when the caller expects Health.
showHealth(decodeAs("SyncResult", payload));
