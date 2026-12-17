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

/** A refusal the test's daemon makes is `{ status, message }`: here it is the error the page's own client throws for it. */
async function call(method, path, body) {
  try {
    return await tabState().request(method, path, body);
  } catch (error) {
    if (error !== null && typeof error === "object" && !(error instanceof Error) && "status" in error) {
      throw new ApiError(/** @type {number} */ (error.status), /** @type {any} */ (error).message ?? "refused", null);
    }
    throw error;
  }
}

export const api = {
  get: (/** @type {string} */ path) => call("GET", path, undefined),
  post: (/** @type {string} */ path, /** @type {unknown} */ body) => call("POST", path, body),
};
