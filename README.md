# SWAT+ Studio

**Version 1.4.1 (alpha)**

SWAT+ Studio is software for the calibration and analysis of SWAT+ models. The program offers a complete setup, sensitivity analysis, calibration based on a soft/hard approach and a complete evaluation of model outputs. An optional AI assistant, SWAT+ai, can be connected with your own API key to explore the model outputs for a better and faster understanding of warnings and errors faced during the modeling process.

![Home](docs/images/home.png)
*Fig. 01 - Home: the project's river network with the observed stations, and its land use and soil distribution.*

## Workflow

Open a SWAT+ project (the SWAT+ Editor project folder or its TxtInOut), import the observed data on Home, and follow the five steps.

Observed streamflow and evapotranspiration are imported once, on Home, and paired with the model's channels and landscape units automatically. It is recommended to use Weather Extractor (a QGIS plugin) to download USGS or ANA observed data. The plugin is available at <https://github.com/ECRIPPEL/weather-extractor> and can also download ET at the LSU level.

### 1. Setup Check

Reads the SWAT+ input files and lists what looks wrong before you run: errors that stop or distort a run, and warnings worth a look. The rules follow the SWAT+ source code and the SWAT+ Editor's model check; the Rule catalog lists each one with its sources.

![Setup Check](docs/images/setup_check.png)
*Fig. 02 - Setup Check: errors and warnings found in the input files, with the evidence of each finding.*

### 2. Run

*Run SWAT+* sets the period, time step, model options and outputs to print, and runs the model. *Sensitivity Analysis* runs a Morris screening (LH-OAT) of the parameters you choose and plots μ* against σ for the targets chosen in *Run SWAT+*.

![Sensitivity Analysis](docs/images/sensitivity.png)
*Fig. 03 - Sensitivity Analysis: the parameters to screen, their ranges and the Morris design.*

### 3. Calibration

SWAT+ Studio offers the HMSCal method, a hierarchical multiscale calibration that starts with the annual water balance (runoff coefficient, multisite baseflow index and/or evapotranspiration targets) and then progresses to monthly and daily streamflow targets (NSE, KGE). The method also runs the Morris screening at each scale. The calibration also includes a standard hard calibration approach, with streamflow targets chosen by the user.

![Calibration](docs/images/calibration.png)
*Fig. 04 - Calibration: the six HMSCal blocks, from the annual water balance to monthly and daily streamflow.*

### 4. Validation

Runs a model over years it was not fitted on: the last run, or every accepted parameter set of a calibration. The validated model then shows in the Evaluation beside the others.

### 5. Evaluation

Water, nitrogen, phosphorus and carbon balance diagrams for the basin, a subbasin or an HRU; observed against simulated streamflow with NSE, KGE, PBIAS, R² and the Moriasi et al. (2015) ratings; ET by landscape unit against MODIS or OpenET; plots of any printed output; LAI curves by land use.

![Water and Nutrient balance](docs/images/water_balance.png)
*Fig. 05 - Water and Nutrient balance: average annual water balance of the whole basin (mm/yr).*

![Time series](docs/images/time_series.png)
*Fig. 06 - Time series: observed against simulated monthly flow at a gauge, with the goodness-of-fit metrics and their Moriasi et al. (2015) ratings.*

![Model outputs](docs/images/model_outputs.png)
*Fig. 07 - Model outputs: monthly flow into three SWAT-DEG channels.*

## AI assistant: SWAT+ai (optional)

SWAT+ Studio works fully without AI. Its AI assistant, SWAT+ai, is developed as a separate tool; to use it, include an OpenAI or Anthropic API key, or sign in with a ChatGPT Plus or Pro account. The AI is connected to help explain the findings of the Setup Check and make the process faster. Each API request is a fixed question about one screen: SWAT+ai sends the findings, a short summary of the project and passages of the SWAT+ I/O documentation, and the answer cites those passages.

<p align="center">
  <img src="docs/images/swatplusai_helping.png" alt="SWAT+ai explains a failed run: the SWAT+ executable is older than the project's files" width="45%">
  <img src="docs/images/swatplusai_problem_solved.png" alt="With the SWAT+ executable of the project's revision chosen, the model runs" width="45%">
</p>
<p align="center"><em>Fig. 08 - Example of the LLM assistant in use: (a) SWAT+ai identifies an incorrect version of the SWAT+ executable; (b) with the new executable chosen, the model runs.</em></p>

To add your key, click the *SWAT+ai* box at the bottom of the sidebar (or open Settings), choose the provider and paste the key, or choose ChatGPT and sign in. SWAT+ Studio keeps your API key in the Windows Credential Manager and a ChatGPT session encrypted for your Windows user, never in the project.

SWAT+ai answers with the AI you choose, and says before each question which one it is and how it is paid (your ChatGPT plan, or an API key billed per request). Signing out of ChatGPT or removing the key in use turns the AI off: another saved key is never used in its place until you choose it in the same box, where you can also turn the AI off.

## Architecture

SWAT+ Studio is desktop window (pywebview) that hosts the user interface (React and TypeScript), which talks over HTTP to a local API (Python and FastAPI) that only accepts the app's own session. Behind the API, project management reads the SWAT+ TxtInOut files, the observed data, pairs the gauges with the channels and reads the model outputs (the SWAT+ files and a Parquet cache). The scientific engine runs the Setup Check, SWAT+, the Morris sensitivity analysis, the HMSCal calibration and validation, and the evaluation. The SWAT+ai assistant is a separate package: it gathers the project's context, passages of the SWAT+ I/O documentation and the outputs, and its agent harness is the only part that reaches an external AI service, over HTTPS, with the credential kept in Windows.

![Architecture](docs/images/SWAT_Studio.png)
*Fig. 09 - Architecture of SWAT+ Studio: the desktop window, the user interface and the local API, with project management, the scientific engine and the SWAT+ai assistant behind it.*

## Installation

**Portable app (Windows 10 and 11).** Download `SWATplus-Studio-1.4.1-win64.zip` from [Releases](https://github.com/ECRIPPEL/swatplus-studio/releases), unzip it and run `SWATplus-Studio.exe`. The app is not signed yet; if Windows blocks it, run in PowerShell:

```powershell
Get-ChildItem -Path "C:\path\to\SWATplus-Studio" -Recurse | Unblock-File
```

## Compatibility

- SWAT+ projects written by SWAT+ Editor 3.0 or newer (SWAT+ rev 61 and 62). Projects in the rev 60 format are not read.
- The SWAT+ executable is chosen with the Browse button on the Run screen (it opens in the SWAT+ Editor's executables). The calibration has been checked with rev 61.0.2.61.
- The portable app needs Windows 10 or 11 (it uses the Microsoft Edge WebView2 runtime). The source install is also tested on Linux.

## Citation

If you use SWAT+ Studio, please cite:

> Rippel, E. C. (2026). *SWAT+ Studio* (version 1.4.1) [Computer software]. https://github.com/ECRIPPEL/swatplus-studio

The HMSCal calibration method (Original code in R)

> Rippel, E. C. (2026). *swatplus-hmscal: Hierarchical Multiscale Calibration (HMSCal) of SWAT+ guided by Adaptive Sensitivity Analysis* (version 1.1.0) [Computer software]. https://doi.org/10.5281/zenodo.19793606

## License

MIT. See [LICENSE](LICENSE).
