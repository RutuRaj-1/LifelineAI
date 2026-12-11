import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth, ROLE_HOME } from "../lib/auth";
import { api, ApiError, hospitalStaffApi } from "../lib/api";
import { isFirebaseAuthConfigured, signInWithGooglePopup } from "../lib/firebase";
import Banner from "../components/Banner";
import GoogleSignInButton from "../components/GoogleSignInButton";

type LoginPortal = "personal" | "hospital" | "doctor";
type PortalMode = "signin" | "create";

const PORTAL_CARDS: Array<{ id: LoginPortal; title: string; subtitle: string; icon: string }> = [
  { id: "personal", title: "Personal", subtitle: "Patient & Family", icon: "🫀" },
  { id: "hospital", title: "Hospital", subtitle: "Sign in as Hospital", icon: "🏥" },
  { id: "doctor", title: "Doctor", subtitle: "Sign in as Doctor", icon: "🩺" },
];

export default function Login() {
  const { login, loginWithGoogle, register, refreshMe } = useAuth();
  const nav = useNavigate();

  const [portal, setPortal] = useState<LoginPortal>("personal");
  const [mode, setMode] = useState<PortalMode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  // Hospital applicant create-profile fields
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");

  // Doctor invite-activation profile fields
  const [inviteToken, setInviteToken] = useState("");
  const [specialty, setSpecialty] = useState("Emergency Medicine");
  const [qualification, setQualification] = useState("MD");

  const [error, setError] = useState<string | null>(null);
  const [passwordBusy, setPasswordBusy] = useState(false);
  const [googleBusy, setGoogleBusy] = useState(false);
  const busy = passwordBusy || googleBusy;

  function switchPortal(next: LoginPortal) {
    setPortal(next);
    setMode("signin");
    setError(null);
  }

  function routeAuthenticatedUser(role: keyof typeof ROLE_HOME) {
    nav(ROLE_HOME[role]);
  }

  async function handleSignInSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setPasswordBusy(true);
    try {
      const me = await login(email, password);
      if (portal === "hospital" && me.role !== "hospital" && me.role !== "applicant" && me.role !== "admin") {
        setError(`This email belongs to a '${me.role}' account. Switch to Personal sign in or register a Hospital Representative account.`);
        return;
      }
      if (portal === "doctor" && me.role !== "doctor" && me.role !== "admin") {
        setError(`This email belongs to a '${me.role}' account. Accept a Hospital Doctor invitation under Activate Doctor Profile or use Personal sign in.`);
        return;
      }
      routeAuthenticatedUser(me.role);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not sign in");
    } finally {
      setPasswordBusy(false);
    }
  }

  async function handleCreateHospitalProfile(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setPasswordBusy(true);
    try {
      await register({
        role: "applicant",
        full_name: fullName.trim(),
        email: email.trim(),
        password,
        phone: phone.trim() || undefined,
      });
      nav("/hospital/apply");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create hospital representative account");
    } finally {
      setPasswordBusy(false);
    }
  }

  async function handleActivateDoctorProfile(e: FormEvent) {
    e.preventDefault();
    if (!inviteToken.trim()) {
      setError("Enter the staff invitation token issued by your hospital.");
      return;
    }
    setError(null);
    setPasswordBusy(true);
    try {
      const res = await hospitalStaffApi.acceptInvitation({
        token: inviteToken.trim(),
        full_name: fullName.trim() || undefined,
        password: password || undefined,
        phone: phone.trim() || undefined,
        specialty: specialty.trim() || undefined,
        qualification: qualification.trim() || undefined,
      });
      api.setToken(res.access_token);
      const updatedMe = await refreshMe();
      nav(ROLE_HOME[(updatedMe || res.user).role]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not activate doctor profile");
    } finally {
      setPasswordBusy(false);
    }
  }

  async function handleGoogleLogin() {
    setError(null);
    setGoogleBusy(true);
    try {
      const { idToken } = await signInWithGooglePopup();
      const targetRole = portal === "hospital" ? "applicant" : "family";
      const allowCreate = portal !== "doctor";
      const me = await loginWithGoogle(idToken, targetRole, allowCreate);
      if (portal === "hospital" && me.role !== "hospital" && me.role !== "applicant" && me.role !== "admin") {
        setError(`This Google account is linked to a '${me.role}' profile. Use Personal sign in or a hospital email.`);
        return;
      }
      if (portal === "doctor" && me.role !== "doctor" && me.role !== "admin") {
        setError(`This Google account is linked to a '${me.role}' profile, not a Doctor profile.`);
        return;
      }
      routeAuthenticatedUser(me.role);
    } catch (err) {
      if (err instanceof ApiError || err instanceof Error) {
        setError(err.message);
      } else {
        setError("Could not sign in with Google");
      }
    } finally {
      setGoogleBusy(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-screen max-w-lg flex-col justify-center px-4 py-10 sm:px-6">
      <div className="mb-6 text-center">
        <p className="text-2xl" aria-hidden>🫀</p>
        <h1 className="mt-2 font-display text-2xl font-semibold text-navy-900">LifeLine AI</h1>
        <p className="mt-1 text-sm text-navy-900/60">Patient-triggered emergency pre-arrival intelligence</p>
      </div>

      {/* Three Portal Selection Boxes */}
      <div className="mb-4 grid grid-cols-3 gap-2.5" role="tablist" aria-label="Sign in portal selection">
        {PORTAL_CARDS.map((card) => {
          const active = portal === card.id;
          return (
            <button
              key={card.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => switchPortal(card.id)}
              className={`group flex flex-col items-center justify-center rounded-xl border px-2.5 py-3 text-center transition-all ${
                active
                  ? "border-teal-600 bg-teal-50/80 text-navy-900 shadow-sm ring-2 ring-teal-600/20"
                  : "border-navy-900/15 bg-white text-navy-900/70 hover:border-teal-600/40 hover:bg-navy-900/[0.02]"
              }`}
            >
              <span className="text-lg leading-none" aria-hidden>{card.icon}</span>
              <span className={`mt-1.5 text-xs font-semibold sm:text-sm ${active ? "text-teal-800" : "text-navy-900"}`}>
                {card.title}
              </span>
              <span className="mt-0.5 text-[10px] leading-tight text-navy-900/55 sm:text-[11px]">
                {card.subtitle}
              </span>
            </button>
          );
        })}
      </div>

      <div className="card space-y-4 p-6">
        {error && <Banner>{error}</Banner>}

        {/* Sub-mode switcher for Hospital & Doctor */}
        {portal !== "personal" && (
          <div className="flex rounded-lg border border-navy-900/10 bg-navy-900/[0.03] p-1 text-xs font-medium">
            <button
              type="button"
              onClick={() => { setMode("signin"); setError(null); }}
              className={`flex-1 rounded-md py-1.5 transition ${
                mode === "signin" ? "bg-white text-navy-900 shadow-sm font-semibold" : "text-navy-900/60 hover:text-navy-900"
              }`}
            >
              Sign in with Gmail & Password
            </button>
            <button
              type="button"
              onClick={() => { setMode("create"); setError(null); }}
              className={`flex-1 rounded-md py-1.5 transition ${
                mode === "create" ? "bg-white text-teal-800 shadow-sm font-semibold" : "text-navy-900/60 hover:text-navy-900"
              }`}
            >
              {portal === "hospital" ? "Create Hospital Profile" : "Create Doctor Profile"}
            </button>
          </div>
        )}

        {/* PORTAL 1: NORMAL SIGN IN OR PORTAL 2/3 SIGN IN */}
        {(portal === "personal" || mode === "signin") && (
          <form onSubmit={handleSignInSubmit} className="space-y-4">
            <div className="rounded-lg border border-navy-900/10 bg-navy-900/[0.02] px-3 py-2 text-xs text-navy-900/70">
              {portal === "personal" && "Sign in as a Patient or Family Caregiver using your Gmail & password or Google."}
              {portal === "hospital" && "Sign in as Hospital Staff / Administrator, or as an Applicant to complete your Hospital Profile."}
              {portal === "doctor" && "Sign in as a Doctor using your Gmail & password or Google to access clinical cases & credentials."}
            </div>

            <div>
              <label className="label">Gmail / Email</label>
              <input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </div>
            <div>
              <label className="label">Password</label>
              <input className="input" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
            <button className="btn-primary w-full" disabled={busy}>
              {passwordBusy
                ? "Signing in…"
                : portal === "hospital"
                ? "Sign in as Hospital"
                : portal === "doctor"
                ? "Sign in as Doctor"
                : "Sign in"}
            </button>

            {isFirebaseAuthConfigured() && (
              <>
                <div className="flex items-center gap-3 text-xs text-navy-900/40">
                  <span className="h-px flex-1 bg-navy-900/10" />
                  <span>or</span>
                  <span className="h-px flex-1 bg-navy-900/10" />
                </div>
                <GoogleSignInButton
                  label={
                    googleBusy
                      ? "Connecting to Google…"
                      : portal === "hospital"
                      ? "Continue as Hospital with Google"
                      : portal === "doctor"
                      ? "Sign in as Doctor with Google"
                      : "Sign in with Google"
                  }
                  disabled={busy}
                  onClick={handleGoogleLogin}
                />
              </>
            )}
          </form>
        )}

        {/* PORTAL 2 CREATE PROFILE: HOSPITAL APPLICANT REGISTRATION */}
        {portal === "hospital" && mode === "create" && (
          <form onSubmit={handleCreateHospitalProfile} className="space-y-3.5">
            <div className="rounded-lg border border-teal-200 bg-teal-50/60 px-3 py-2 text-xs text-teal-900">
              Create your Hospital Representative login with Gmail & password. Right after signing in, you will fill out and submit your Hospital Profile.
            </div>
            <div>
              <label className="label">Representative Full Name</label>
              <input className="input" required placeholder="e.g. Anil Verma" value={fullName} onChange={(e) => setFullName(e.target.value)} />
            </div>
            <div>
              <label className="label">Gmail / Official Email</label>
              <input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="label">Password (min 8 chars)</label>
                <input className="input" type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} />
              </div>
              <div>
                <label className="label">Phone (optional)</label>
                <input className="input" placeholder="+91-..." value={phone} onChange={(e) => setPhone(e.target.value)} />
              </div>
            </div>
            <button className="btn-primary w-full" disabled={busy}>
              {busy ? "Creating Profile…" : "Create Hospital Account & Continue"}
            </button>
            {isFirebaseAuthConfigured() && (
              <>
                <div className="flex items-center gap-3 text-xs text-navy-900/40">
                  <span className="h-px flex-1 bg-navy-900/10" />
                  <span>or</span>
                  <span className="h-px flex-1 bg-navy-900/10" />
                </div>
                <GoogleSignInButton
                  label={busy ? "Connecting to Google…" : "Continue with Google & Create Hospital Profile"}
                  disabled={busy}
                  onClick={handleGoogleLogin}
                />
              </>
            )}
          </form>
        )}

        {/* PORTAL 3 CREATE PROFILE: DOCTOR STAFF INVITATION ACTIVATION */}
        {portal === "doctor" && mode === "create" && (
          <form onSubmit={handleActivateDoctorProfile} className="space-y-3.5">
            <div className="rounded-lg border border-teal-200 bg-teal-50/60 px-3 py-2 text-xs text-teal-900">
              Activate your Doctor account using the single-use invite token sent by your Hospital Administrator, then set your password to open the Doctor Dashboard and submit credentials.
            </div>
            <div>
              <label className="label">Hospital Invite Token</label>
              <input
                className="input font-mono text-xs"
                required
                placeholder="Paste invitation token from Hospital Staff tab"
                value={inviteToken}
                onChange={(e) => setInviteToken(e.target.value)}
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="label">Full Name</label>
                <input className="input" placeholder="Dr. Full Name" value={fullName} onChange={(e) => setFullName(e.target.value)} />
              </div>
              <div>
                <label className="label">Password (min 8 chars)</label>
                <input className="input" type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} />
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="label">Specialty</label>
                <input className="input" value={specialty} onChange={(e) => setSpecialty(e.target.value)} />
              </div>
              <div>
                <label className="label">Qualification</label>
                <input className="input" value={qualification} onChange={(e) => setQualification(e.target.value)} />
              </div>
            </div>
            <button className="btn-primary w-full" disabled={busy}>
              {busy ? "Activating Doctor Profile…" : "Activate & Open Doctor Dashboard"}
            </button>
          </form>
        )}

        {/* Footer links */}
        <div className="border-t border-navy-900/10 pt-3 text-center text-xs text-navy-900/60 space-y-1">
          {portal === "personal" && (
            <p className="text-sm">
              New patient or family member?{" "}
              <Link to="/register" className="text-teal-600 hover:underline">
                Create an account
              </Link>
            </p>
          )}
          <p>
            Representing a hospital?{" "}
            <Link to="/hospital/apply" className="font-medium text-teal-700 hover:underline">
              Submit Institutional Onboarding
            </Link>
          </p>
          <p>
            Invited to join a hospital team?{" "}
            <Link to="/hospital/accept-invite" className="font-medium text-teal-700 hover:underline">
              Accept Staff Invitation
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
