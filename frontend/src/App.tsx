import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth, ROLE_HOME } from "./lib/auth";
import { Role } from "./lib/api";
import Navbar from "./components/Navbar";
import LandingPage from "./pages/LandingPage";
import Login from "./pages/Login";
import Register from "./pages/Register";
import PatientHome from "./pages/PatientHome";
import HospitalDashboard from "./pages/HospitalDashboard";
import DoctorDashboard from "./pages/DoctorDashboard";
import FamilyPortal from "./pages/FamilyPortal";
import HospitalOnboarding from "./pages/HospitalOnboarding";
import AdminConsole from "./pages/AdminConsole";

function Protected({ role, roles, children }: { role?: Role; roles?: Role[]; children: JSX.Element }) {
  const { me, loading } = useAuth();
  if (loading) return null;
  if (!me) return <Navigate to="/login" replace />;
  const allowed = roles || (role ? [role] : []);
  if (!allowed.includes(me.role)) return <Navigate to={ROLE_HOME[me.role]} replace />;
  return children;
}

export default function App() {
  return (
    <>
      <Navbar />
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />
        <Route path="/patient" element={<Protected role="patient"><PatientHome /></Protected>} />
        <Route path="/patient/emergency/:caseId" element={<Protected roles={["patient", "family"]}><PatientHome /></Protected>} />
        <Route path="/hospital" element={<Protected roles={["hospital", "applicant"]}><HospitalDashboard /></Protected>} />
        <Route path="/hospital/apply" element={<HospitalOnboarding mode="apply" />} />
        <Route path="/hospital/accept-invite" element={<HospitalOnboarding mode="accept-invite" />} />
        <Route path="/admin" element={<Protected role="admin"><AdminConsole /></Protected>} />
        <Route path="/doctor" element={<Protected role="doctor"><DoctorDashboard /></Protected>} />
        <Route path="/family" element={<Protected roles={["family", "patient"]}><FamilyPortal /></Protected>} />
        <Route path="/family/households/:householdId" element={<Protected roles={["family", "patient"]}><FamilyPortal /></Protected>} />
        <Route path="/family/households/:householdId/members/:patientId" element={<Protected roles={["family", "patient"]}><FamilyPortal /></Protected>} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  );
}
