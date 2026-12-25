/** Join truthy class-name tokens cleanly without external dependencies. */
export function cn(
  ...values: Array<string | false | null | undefined>
): string {
  return values.filter(Boolean).join(' ')
}
