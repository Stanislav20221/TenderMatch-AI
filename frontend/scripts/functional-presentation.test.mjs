import assert from "node:assert/strict";
import test from "node:test";
import { functionalPresentation } from "../lib/compatibility-presentation.ts";

test("functional evidence is presented separately from technical constraints", () => {
  assert.match(functionalPresentation("confirmed").label, /Функция подтверждена/);
  assert.match(functionalPresentation("review").label, /инженерной проверки/);
  assert.match(functionalPresentation("incompatible").label, /противоречие/);
  assert.match(functionalPresentation("not_assessed").label, /не проверена/);
});
