import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, HospitalOnboardingApplicationItem, onboardingApi } from "../lib/api";
import Banner from "../components/Banner";

export default function HospitalApplicantDashboard() {
  const [applications, setApplications] = useState<HospitalOnboardingApplicationItem[]>();
  const [error, setError] = useState("");
  const [creating, setCreating] = useState<number>();

  useEffect(() => {
    let active = true;
    onboardingApi.listMyApplications()
      .then((rows) => { if (active) setApplications(rows); })
      .catch(() => { if (active) setError("Could not load your hospital profiles."); });
    return () => { active = false; };
  }, []);

  async function createProfile(id: number) {
    setCreating(id);
    setError("");
    try {
      const updated = await onboardingApi.createHospitalProfile(id);
      setApplications((rows) => rows?.map((row) => row.id === id ? updated : row));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create the hospital profile.");
    } finally {
      setCreating(undefined);
    }
  }

  const hospitals = applications?.filter((row) => row.status !== "WITHDRAWN") ?? [];
  return (
    <main className="mx-auto max-w-5xl space-y-5 px-5 py-8">
      <h1 className="font-display text-2xl font-bold text-navy-900">
        {hospitals.length === 1 ? `${hospitals[0].institution_name} Dashboard` : "Hospital Dashboard"}
      </h1>
      {error && <Banner>{error}</Banner>}
      {!applications && !error && <p role="status">Loading hospital profiles…</p>}
      {applications && !hospitals.length && <p>Start a hospital application to set up your profile.</p>}
      {hospitals.map((hospital) => (
        <section key={hospital.id} className="card space-y-3 p-5">
          <h2 className="font-semibold text-navy-900">{hospital.institution_name}</h2>
          <p className="text-sm">{[hospital.city, hospital.state].filter(Boolean).join(", ")} · {hospital.application_reference}</p>
          <p className="text-sm">{hospital.hospital_id ? "Hospital profile created" : hospital.status === "DRAFT" ? "Application draft" : hospital.status.replaceAll("_", " ")}</p>
          <p className="text-sm text-navy-900/75">Staff access, referrals, and bed operations become available after institutional approval.</p>
          {!hospital.hospital_id && hospital.status === "DRAFT" && (
            <button type="button" className="btn-primary text-sm" disabled={creating != null} onClick={() => void createProfile(hospital.id)}>
              {creating === hospital.id ? "Creating hospital…" : "Create Hospital"}
            </button>
          )}
        </section>
      ))}
      <Link className="btn-secondary text-sm" to="/hospital/apply">Manage hospital application</Link>
    </main>
  );
}
