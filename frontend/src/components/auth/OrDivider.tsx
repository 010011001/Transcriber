/** "───── OR ─────" divider between the email form and the OAuth buttons. */

export default function OrDivider() {
  return (
    <div data-testid="or-divider" className="flex items-center gap-3 my-5">
      <div className="flex-1 h-px bg-surface-container-high" />
      <span className="text-[11px] font-semibold tracking-wider text-on-surface-variant">OR</span>
      <div className="flex-1 h-px bg-surface-container-high" />
    </div>
  );
}
