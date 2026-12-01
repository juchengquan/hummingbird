/**
 * The error codes a backend error envelope (`{ code, message }`) carries,
 * so the client can render typed inline UI rather than generic toasts.
 */

export type ApiErrorCode =
  | 'auth'
  | 'auth_required'
  | 'rate_limit'
  | 'context_window'
  | 'invalid_model'
  | 'unknown_model'
  | 'invalid_attachment'
  /** Contract 0.9.0 (harness trials): `forwardedProps.agent` refusals on
   *  `/v1/runs` — see `AGENT_UNAVAILABLE_MESSAGE`. */
  | 'unknown_agent'
  | 'agent_unavailable'
  | 'agent_interactive_only'
  | 'provider'
  | 'aborted'
  | 'unknown'

/**
 * `auth_required` — the *caller* isn't signed in and the server requires
 * sign-in for AI routes (`REQUIRE_AUTH_FOR_AI`). Distinct from `auth`,
 * which means the server's/provider's API key is missing or rejected
 * (the client's mock-response fallback keys off `auth`, never this).
 * Always `401 { code: 'auth_required', message }`.
 */
export const AUTH_REQUIRED_CODE = 'auth_required' satisfies ApiErrorCode

export const AUTH_REQUIRED_MESSAGE = 'Sign in to use AI features on this server.'

/**
 * `invalid_attachment` — the backend can't give the model something the
 * user attached (agent-py's `/v1/runs`: an unsupported image / document
 * type, a file over its size limit, too many images or documents).
 * Always `400 { code: 'invalid_attachment', message }`, before the run
 * exists.
 */
export const INVALID_ATTACHMENT_MESSAGE =
  "An attached file or image can't be sent to the model — it may be too large, of an unsupported type, or one too many. Remove it from this chat and retry."

/**
 * `unknown_agent` / `agent_unavailable` / `agent_interactive_only` — the
 * chat's agent (harness trials wave 3) can't run this turn on this server:
 * an id it doesn't know, one it doesn't offer for the model, or any agent
 * but Standard on a background task. Always `400`, before the run exists;
 * the chat shows them as one bubble (`agent_unavailable`).
 */
export const AGENT_UNAVAILABLE_MESSAGE =
  "This agent can't run this message on this server — pick Standard in the Agent menu, or another model, and retry."

/** True when an error envelope (or SSE error frame) carries `auth_required`. */
export function isAuthRequiredError(
  error: { code?: string | null } | null | undefined,
): boolean {
  return error?.code === AUTH_REQUIRED_CODE
}
