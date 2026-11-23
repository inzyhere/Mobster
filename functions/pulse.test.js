const test = require("node:test");
const assert = require("node:assert/strict");
const { validateStreamId, validateExpression, PulseError, EXPRESSIONS } = require("./pulse");

test("Pulse accepts bounded Mobster stream identifiers", () => {
  assert.equal(validateStreamId("stream_123"), "stream_123");
  assert.throws(() => validateStreamId("../other-stream"), error =>
    error instanceof PulseError && error.code === "invalid_stream_id");
  assert.throws(() => validateStreamId(""), error =>
    error instanceof PulseError && error.code === "invalid_stream_id");
});

test("Pulse accepts expressive states and rejects arbitrary or approval-button values", () => {
  for (const expression of EXPRESSIONS) assert.equal(validateExpression(expression), expression);
  assert.throws(() => validateExpression("like"), error =>
    error instanceof PulseError && error.code === "invalid_expression");
  assert.throws(() => validateExpression("free-form user text"), error =>
    error instanceof PulseError && error.code === "invalid_expression");
});
