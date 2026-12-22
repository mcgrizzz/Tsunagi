import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

test("standalone lint exceptions name a rule and apply to one line", () => {
  const directive = /^\s*(?:\/\/|\/\*)\s*(?:oxlint|eslint)-disable\b(?!-(?:next-)?line\s+[\w@])/;
  for (const dir of ["src", "examples", "test", "scripts"]) {
    const directory = join(import.meta.dirname, "..", dir);
    for (const file of readdirSync(directory, { recursive: true })) {
      if (!/\.[cm]?[jt]sx?$/.test(file) || (dir === "src" && file === "generated.ts")) continue;
      const path = join(directory, file);
      const lines = readFileSync(path, "utf8").split("\n");
      const index = lines.findIndex((line) => directive.test(line));
      if (index !== -1)
        assert.fail(
          `${path}:${index + 1}: remove the directive and run npm run lint in packages/typescript.` +
            " Fix the issue or justify a one-line exception for the specific rule.",
        );
    }
  }
});
