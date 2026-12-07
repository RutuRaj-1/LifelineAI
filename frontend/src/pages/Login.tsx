import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth, ROLE_HOME } from "../lib/auth";
import { ApiError } from "../lib/api";
import Banner from "../components/Banner";

export default function Login() {
  const { login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const me = await login(email, password);
      nav(ROLE_HOME[me.role]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not sign in");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6 py-12">
      <div className="mb-8 text-center">
        <p className="text-2xl" aria-hidden>🫀</p>
        <h1 className="mt-2 font-display text-2xl font-semibold text-navy-900">LifeLine AI</h1>
        <p className="mt-1 text-sm text-navy-900/60">Patient-triggered emergency pre-arrival intelligence</p>
      </div>
      <form onSubmit={submit} className="card space-y-4 p-6">
        {error && <Banner>{error}</Banner>}
        <div>
          <label className="label">Email</label>
          <input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <label className="label">Password</label>
          <input className="input" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        <button className="btn-primary w-full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        <p className="text-center text-sm text-navy-900/60">
          New patient or family member? <Link to="/register" className="text-teal-600 hover:underline">Create an account</Link>
        </p>
        <div className="border-t border-navy-900/10 pt-3 text-center text-xs text-navy-900/60 space-y-1">
          <p>
            Representing a hospital?{" "}
            <Link to="/hospital/apply" className="text-teal-700 font-medium hover:underline">
              Submit Institutional Onboarding
            </Link>
          </p>
          <p>
            Invited to join a hospital team?{" "}
            <Link to="/hospital/accept-invite" className="text-teal-700 font-medium hover:underline">
              Accept Staff Invitation
            </Link>
          </p>
        </div>
      </form>
    </div>
  );
}
