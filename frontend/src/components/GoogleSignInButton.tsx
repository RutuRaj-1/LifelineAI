interface Props {
  label?: string;
  disabled?: boolean;
  onClick: () => void;
}

export default function GoogleSignInButton({ label = "Sign in with Google", disabled = false, onClick }: Props) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="flex w-full items-center justify-center gap-2.5 rounded-lg border border-navy-900/15 bg-white px-4 py-2.5 text-sm font-medium text-navy-900 shadow-sm transition hover:bg-navy-900/[0.03] disabled:cursor-not-allowed disabled:opacity-60"
    >
      <svg className="h-4 w-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
        <path
          fill="#4285F4"
          d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z"
        />
        <path
          fill="#34A853"
          d="M12 24c3.3 0 6.08-1.09 8.1-2.96l-3.88-3.05c-1.09.74-2.5 1.18-4.22 1.18-3.23 0-5.98-2.18-6.96-5.12H1.04v3.14C3.05 21.18 7.2 24 12 24Z"
        />
        <path
          fill="#FBBC05"
          d="M5.04 14.05c-.25-.74-.39-1.53-.39-2.35s.14-1.61.39-2.35V6.21H1.04C.38 7.53 0 9.02 0 11.7s.38 4.17 1.04 5.49l4-3.14Z"
        />
        <path
          fill="#EA4335"
          d="M12 4.75c1.8 0 3.41.62 4.68 1.83l3.5-3.5C18.07 1.19 15.3 0 12 0 7.2 0 3.05 2.82 1.04 6.21l4 3.14c.98-2.94 3.73-4.6 6.96-4.6Z"
        />
      </svg>
      <span>{label}</span>
    </button>
  );
}
