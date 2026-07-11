/** "I agree to the Terms of Service and Privacy Policy" — sits OUTSIDE the
 * signup action box (below it) per the auth-redesign locked decisions. */

interface TermsCheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
}

export default function TermsCheckbox({ checked, onChange }: TermsCheckboxProps) {
  return (
    <label
      data-testid="terms-checkbox-label"
      className="flex items-start gap-2.5 cursor-pointer select-none text-[13px] text-on-surface-variant"
    >
      <input
        type="checkbox"
        data-testid="terms-checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 w-4 h-4 shrink-0 accent-primary cursor-pointer"
      />
      <span>
        I agree to the{' '}
        <a
          href="/terms"
          target="_blank"
          rel="noopener noreferrer"
          data-testid="terms-link"
          className="text-primary font-semibold hover:underline"
        >
          Terms of Service
        </a>{' '}
        and{' '}
        <a
          href="/privacy"
          target="_blank"
          rel="noopener noreferrer"
          data-testid="privacy-link"
          className="text-primary font-semibold hover:underline"
        >
          Privacy Policy
        </a>
      </span>
    </label>
  );
}
