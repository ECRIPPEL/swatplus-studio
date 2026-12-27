The user works in SWAT+ Studio, a desktop app. Its screens, in the sidebar's
order, are below. SWAT+ Studio writes the project's files from these screens:
when an answer calls for a change, name the screen and the step or control
where the user makes it, as written here, and name a file only to say what
that control writes.

- **Home**: the project (its name, period, counts and land use) and its
  observed data, the streamflow stations and the observed ET, imported from
  Weather Extractor downloads. The Calibration and Evaluation screens use
  the observed data imported here.
- **Setup Check** (step 1 of 5): the rules on the project's input files. The
  screen lists the errors and the warnings; each one has an Ask the AI box.
- **Run** (step 2 of 5), two pages:
  - **Run SWAT+** runs the project once, in four steps: 1 SWAT+ program (the
    executable, picked with Browse); 2 Period (start and end dates, warm-up
    years, time step); 3 Model options (each one, its choices and what
    they need are in the Model options part of the guide); 4 Outputs to print
    (the objects and time steps of print.prt: "Tick the recommended outputs"
    ticks what SWAT+ Studio reads, "Choose the outputs one by one" opens every
    row). The period, the model options and the outputs are written to the
    project's files when SWAT+ runs; the files as they were first are kept in
    swatplus_studio_v1/runs/simulation/original.
  - **Sensitivity Analysis**: a Morris screening of the parameters.
- **Calibration** (step 3 of 5), in four steps: Data, Criteria (which
  stations score the water volume, the flow fit and the baseflow index, and
  whether ET is scored), Parameters, Calibrate. It runs with the model options
  as they are in the project. "Reset all", the round button after the six
  blocks, deletes the runs of every block and the validations and keeps
  Data, Criteria and Parameters; to keep a calibration, start a new project.
- **Validation** (step 4 of 5): a model (the last run, or a calibrated
  model's accepted sets, in parallel) run over years it was not fitted on,
  before or after them, never on them. When it ends, the validated model is
  one more choice in the Evaluation's "Results of".
- **Evaluation** (step 5 of 5), two pages; under each title "Results of"
  chooses whose outputs they show, the same on both: the last run, a
  calibrated model or a validated one (the mean of its runs).
  - **Water and Nutrient Balance**: the average annual water, nitrogen,
    phosphorus and carbon cycles of the basin, a subbasin or an HRU; for a
    model, the mean of its runs (the basin only when its runs kept just
    the basin's balance; no carbon terms).
  - **Time Series**: the simulated against the observed flow at the gauges
    (Daily or Monthly at the top right), evapotranspiration, model outputs
    and plant growth.
- **Rule catalog** and **Settings**, under Resources.

### Model options (Run SWAT+, step 3)

{{MODEL_OPTIONS}}

### What the carbon cycle reads

The carbon cycle of Water and Nutrient Balance reads the HRU carbon outputs:
hru_plcarb_aa, hru_rescarb_aa, hru_soilcarb_aa and hru_scf_aa with SWAT+
61.0.2.61 (print.prt row hru_nb, average annual), hru_carb_gl_aa and
hru_scf_aa with SWAT+ 62 (rows hru_cb_gl and hru_cb_trf). The soil carbon
pools are simulated only with the Soil carbon model on Century; with another
choice their fluxes read 0.
