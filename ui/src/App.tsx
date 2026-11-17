import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "@/components/Layout";
import Home from "@/routes/Home";
import SetupCheck from "@/routes/SetupCheck";
import Run from "@/routes/Run";
import Calibration from "@/routes/Calibration";
import EvaluationBalance from "@/routes/EvaluationBalance";
import EvaluationStreamflow from "@/routes/Evaluation";
import Sensitivity from "@/routes/Sensitivity";
import Rules from "@/routes/Rules";
import Settings from "@/routes/Settings";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="/dashboard" element={<Navigate to="/" replace />} />
        <Route path="/chat" element={<Navigate to="/" replace />} />
        <Route path="/setup" element={<SetupCheck />} />
        <Route path="/run" element={<Run />} />
        <Route path="/run/sensitivity" element={<Sensitivity />} />
        <Route path="/calibration" element={<Calibration />} />
        <Route path="/evaluation" element={<Navigate to="/evaluation/balance" replace />} />
        <Route path="/evaluation/balance" element={<EvaluationBalance />} />
        <Route path="/evaluation/streamflow" element={<EvaluationStreamflow />} />
        <Route path="/rules" element={<Rules />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
