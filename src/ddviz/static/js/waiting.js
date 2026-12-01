// The words of a heavy task that waits for the machine before it starts
// (Issue #409): for a slot that another user's heavy tasks hold, or for free
// memory. The server says so once a second (`waiting_slot`,
// `waiting_memory`, with `seconds` waited).

const WAITS = {
  waiting_slot: "Waiting for other users' tasks…",
  waiting_memory: "Waiting for free memory…",
};

// Returns the text of a progress message of a waiting task, with the seconds
// it has waited; null for any other message.
export function waitingText(message) {
  const what = WAITS[message.stage];
  return what === undefined ? null : `${what} (${message.seconds} s)`;
}
