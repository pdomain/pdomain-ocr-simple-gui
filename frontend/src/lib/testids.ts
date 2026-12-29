// testids.ts — A6.2
// Re-exports pdomain-ui testids and defines app-local testid constants.
//
// Note: @pdomain/pdomain-ui/testids exports individual named constants
// (e.g. APP_SHELL, JOB_ROW) — NOT a TEST_IDS object. We re-export the
// entire namespace as PD_UI_TEST_IDS for callers who want the full catalog.
// The APP_TEST_IDS object below defines constants local to this app.
//
// AppShell / shell testid notes (M6):
// Most shell elements are rendered by @pdomain/pdomain-ui internally and are
// NOT re-tagged here.  The DOM-addressable selectors are split into two groups:
//
//   Via PD_UI_TEST_IDS (pdomain-ui testids catalog):
//     PD_UI_TEST_IDS.SHORTCUTS_HELP_BUTTON = "shortcuts-help-button"
//     PD_UI_TEST_IDS.SETTINGS_SLOT_TRIGGER  = "settings-slot-trigger"
//     PD_UI_TEST_IDS.SETTINGS_MODAL         = "settings-modal"
//     PD_UI_TEST_IDS.SETTINGS_MODAL_CLOSE   = "settings-modal-close"
//     PD_UI_TEST_IDS.SETTINGS_APPEARANCE_THEME_DARK / _LIGHT
//     PD_UI_TEST_IDS.SETTINGS_APPEARANCE_DENSITY_COMPACT / _NORMAL / _COMFORTABLE
//     PD_UI_TEST_IDS.SETTINGS_APPEARANCE_FONT_SCALE_SLIDER
//     PD_UI_TEST_IDS.APP_SHELL, APP_SHELL_HEADER, APP_SHELL_MAIN, etc.
//
//   Via APP_TEST_IDS (defined below) — pdomain-ui renders these testids
//   but does NOT export them as named constants from its testids catalog:
//     appHeader         = "app-header"        (app-owned outer <header>)
//     jobsPillCount     = "jobs-pill-count"   (active-jobs count badge)
//     shortcutsCheatsheet = "shortcuts-cheatsheet" (? overlay dialog)
//
//   Prefs controls (theme/density/fontScale) live entirely inside
//   pdomain-ui's AppShell.  Test via GET/PUT /api/prefs + reload or via
//   PD_UI_TEST_IDS.SETTINGS_APPEARANCE_* selectors above.
export * as PD_UI_TEST_IDS from "@pdomain/pdomain-ui/testids";

export const APP_TEST_IDS = {
  // ---- AppShell / shell (M6) -------------------------------------------------
  // Rendered by pdomain-ui; testids are hardcoded in library, not exported
  // as named constants.  Define local aliases here so test authors have one
  // stable import.
  appHeader: "app-header",
  jobsPillCount: "jobs-pill-count",
  shortcutsCheatsheet: "shortcuts-cheatsheet",
  deleteOldJobButton: "delete-old-job-button",
  deleteJobDialog: "delete-job-dialog",
  deleteJobCancel: "delete-job-cancel",
  deleteJobConfirm: "delete-job-confirm",
  deleteJobError: "delete-job-error",
  cancelJobButton: "cancel-job-button",
  jobCancelStatus: "job-cancel-status",
  // ---------------------------------------------------------------------------
  homePage: "home-page",
  sourcePickerDropZone: "source-picker-drop",
  sourcePickerFilePick: "source-picker-file-pick",
  sourcePickerPathInput: "source-picker-path-input",
  outputConfigPanel: "output-config-panel",
  outputModeNextToSource: "output-mode-next-to-source",
  outputModeSpecified: "output-mode-specified",
  outputModeManaged: "output-mode-managed",
  outputSpecifiedPath: "output-specified-path",
  copyPathButton: "copy-path-button",
  deviceChooser: "device-chooser",
  batchPagesInput: "batch-pages-input",
  gpuHelpToggle: "gpu-help-toggle",
  gpuHelp: "gpu-help",
  runOcrButton: "run-ocr-button",
  pageRow: "page-row",
  pageViewPage: "page-view-page",
  pageNotFound: "page-not-found",
  pageError: "page-error",
  pageImageCanvas: "page-image-canvas",
  resultsPage: "results-page",
  resultsLoading: "results-loading",
  resultsError: "results-error",
  resultsNotFound: "results-not-found",
  resultsBackHome: "results-back-home",
  rerunFailedButton: "rerun-failed-button",
  resultsRerunError: "results-rerun-error",
  downloadText: "download-text",
  downloadTextJson: "download-text-json",
  recentProjectsList: "recent-projects-list",
  engineSelect: "engine-select",
  languageInput: "language-input",
  pageZoomIn: "page-zoom-in",
  pageZoomOut: "page-zoom-out",
  pageZoomFit: "page-zoom-fit",
  pageZoom100: "page-zoom-100",
  pageZoomViewport: "page-zoom-viewport",
  jobProgressMessage: "job-progress-message",
  pageProgressMessage: "page-progress-message",
  rerunAllButton: "rerun-all-button",
  recentProjectRow: "recent-project-row",
  pagePrevButton: "page-prev-button",
  pageNextButton: "page-next-button",
  pageSaveButton: "page-save-button",
  pageRerunDoctr: "page-rerun-doctr",
  pageRerunTesseract: "page-rerun-tesseract",
  toggleStraightQuotes: "toggle-straight-quotes",
  toggleEmDash: "toggle-em-dash",
  toggleIllustrationPlaceholders: "toggle-illustration-placeholders",
  // ---- Settings: Jobs-location panel ----------------------------------------
  // Injected into pdomain-ui's SettingsModal via AppShell.settingsPanels.
  // The panel id is "jobs"; pdomain-ui renders the tab as
  // "settings-modal-tab-jobs" and the body as "settings-modal-panel-jobs".
  settingsJobsLocationPanel: "settings-modal-panel-jobs",
  settingsJobsLocationTab: "settings-modal-tab-jobs",
  settingsJobsLocationCurrent: "settings-jobs-location-current",
  settingsJobsLocationInput: "settings-jobs-location-input",
  settingsJobsLocationSave: "settings-jobs-location-save",
  settingsJobsLocationReset: "settings-jobs-location-reset",
  settingsJobsLocationError: "settings-jobs-location-error",
  settingsJobsLocationSaved: "settings-jobs-location-saved",
  // ---- Settings: API Token panel ---------------------------------------------
  // Injected into pdomain-ui's SettingsModal via AppShell.settingsPanels.
  // The panel id is "api-token"; pdomain-ui renders the tab as
  // "settings-modal-tab-api-token" and the body as
  // "settings-modal-panel-api-token".
  settingsApiTokenStatus: "settings-api-token-status",
  settingsApiTokenInput: "settings-api-token-input",
  settingsApiTokenReveal: "settings-api-token-reveal",
  settingsApiTokenSave: "settings-api-token-save",
  settingsApiTokenClear: "settings-api-token-clear",
  settingsApiTokenSaved: "settings-api-token-saved",
} as const;
