// The daemon's client for a tab under test (item 3073): `request` asks the test's server, and a request that got no answer
// is the error the page's own client throws for one.
import { tabState } from "./tab.js";

export class ApiError extends Error {
  constructor(status, message, context) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.context = context;
  }
}

export const UNREACHABLE = "Dot could not be reached";

export function unreachable(error) {
  return error instanceof ApiError && error.status === 0 && error.message === UNREACHABLE;
}

export function request(method, path, body) {
  return tabState().request(method, path, body);
}
