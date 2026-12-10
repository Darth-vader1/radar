import { useRef } from "react";

/**
 * Returns a ref that always holds the latest `value`.
 *
 * Lets an effect call the newest version of a function (which closes over current state)
 * while re-running only when the dependencies you list change. Used by the list pages:
 * dropdown filters re-fetch immediately, text search re-fetches only on Enter/submit.
 */
export function useLatest<T>(value: T) {
  const ref = useRef(value);
  ref.current = value;
  return ref;
}
