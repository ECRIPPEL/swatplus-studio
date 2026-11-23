import { Navigate, Route, Routes } from "react-router-dom";
import EvaluationGate from "@/components/EvaluationGate";
import Layout from "@/components/Layout";
import Home from "@/routes/Home";
import SetupCheck from "@/routes/SetupCheck";
import Run from "@/routes/Run";
import Calibration from "@/routes/Calibration";
import Validation from "@/routes/Validation";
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
        <Route path="/validation" element={<Validation />} />
        <Route path="/evaluation" element={<Navigate to="/evaluation/balance" replace />} />
        <Route
          path="/evaluation/balance"
          element={
            <EvaluationGate
              overline="Step 5 of 5"
              title="Water and Nutrient balance"
              desc="Evaluates the annual average balances from SWAT+ outputs."
            >
              <EvaluationBalance />
            </EvaluationGate>
          }
        />
        <Route
          path="/evaluation/streamflow"
          element={
            <EvaluationGate
              overline="Step 5 of 5"
              title="Evaluation"
              desc="Evaluates the last run: water and nutrient balances, the fit to observed data and plant growth."
            >
              <EvaluationStreamflow />
            </EvaluationGate>
          }
        />
        <Route path="/rules" element={<Rules />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
