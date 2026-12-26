// Runtime selector between the mock adapter (`./mockApi`) and the real
// HTTP adapter (`./api`). Every component imports from `@/lib/client`
// so the wiring stays identical regardless of where the data comes from.
//
// `VITE_USE_MOCK=1` (see `ui/.env.development`) forces the mock.
// Without the flag every call goes through the FastAPI
// `swatplus-studio serve` backend.
//
// The two adapters expose the same function names on purpose; the only
// extra symbol is `EndpointNotImplementedError`, which components can
// catch to render a graceful "not implemented yet" placeholder (see
// `useEndpoint`). `assistantConnected` tells the AskBar whether
// `streamAssistantReply` can answer at all; which AI answers is
// `getAssistantInfo`'s.

import * as mockApi from "./mockApi";
import * as realApi from "./api";

const impl = import.meta.env.VITE_USE_MOCK === "1" ? mockApi : realApi;

export const {
  getProject,
  setProjectName,
  pickProjectFolder,
  openProject,
  listSubprojects,
  restartProject,
  getSetupCheck,
  runSetupCheck,
  streamFindingDetail,
  getObservedStations,
  pickObservedFile,
  importObserved,
  peekObserved,
  setStationChannel,
  updateStation,
  getRunSetup,
  saveRunDraft,
  getComputerSettings,
  setParallelRuns,
  startRun,
  getRunStatus,
  getValidation,
  startValidation,
  getValidationJob,
  stopValidation,
  stopRun,
  pickExecutable,
  findObservedData,
  pickDownloadFolder,
  importObservedDownloads,
  revealObservedFolder,
  setAssistantKey,
  getRuleSettings,
  saveRuleSettings,
  chooseAssistant,
  signInChatGPT,
  cancelChatGPTSignIn,
  signOutChatGPT,
  getFindings,
  getGauges,
  getHydrograph,
  getEvaluationSources,
  getCalibrationFinal,
  postprocessCalibration,
  getIterations,
  getLanduse,
  getSoils,
  getBasinNetwork,
  getCalParameters,
  getCalibration,
  startCalibrationBlock,
  getCalibrationJob,
  stopCalibrationBlock,
  resetCalibrationBlock,
  resetCalibration,
  getCalibrationHydrograph,
  getCalibrationRuns,
  getBalance,
  getBalanceOptions,
  getLaiCurves,
  getEtComparison,
  getEtSeries,
  getObservedEt,
  importObservedEt,
  clearObservedEt,
  getRecentActivity,
  streamAssistantReply,
  getAssistantInfo,
  ctxForRoute,
  assistantConnected,
} = impl;

export { EndpointNotImplementedError } from "./api";
export type { ReplyMode, RouteContext } from "./mockApi";
