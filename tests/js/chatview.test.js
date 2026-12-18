// How a chat shows a message's events: a compaction or other internal event stays out of the conversation until the
// details view is on.

import assert from "node:assert/strict";
import test from "node:test";

import { visibleInConversation } from "../../src/dotagent/server/static/js/chatnoise.js";

test("a compaction stays out of the conversation until details are on, and the run's other events stay in it", () => {
  // As the store records one (store/models.py EventRecord, agent/loop.py's compacted data).
  const compacted = {
    id: 7,
    run_id: "run_a",
    ts: 1,
    kind: "compacted",
    data: { summarised_messages: 6, compaction: 1, tokens_before: 120000, tokens_after: 18000, method: "model" },
  };
  assert.equal(visibleInConversation(compacted), false);
  assert.equal(visibleInConversation(compacted, { details: true }), true);
  for (const kind of ["assistant", "tool_call", "tool_result", "user_message"]) {
    assert.equal(visibleInConversation({ id: 8, run_id: "run_a", ts: 2, kind, data: {} }), true);
  }
});
