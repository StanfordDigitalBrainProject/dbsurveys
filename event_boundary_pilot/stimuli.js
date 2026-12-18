/* Resolve assets relative to this file on both preview and battery pages. */
var eventBoundaryPilotAssetBase = new URL('.', document.currentScript.src).href;
/* study_base is the folder that holds manifest.json, lists.json and clips/,
   relative to this file or an absolute public HTTP(S) address. It points at the
   current build in the public survey media bucket; each new build gets a folder
   of its own, named by its build_id. The synthetic study in fixture/ is for tests.
   A local page may set window.eventBoundaryPilotStudyBase first (the private demo does).
   completion_bonus_usd is the bonus promised in the instructions and on the
   final page; the operator pays it through Prolific from the scoring script's
   bonus list, giving the same amount as --bonus-usd. */
var eventBoundaryPilotSettings = {
  study_base: (typeof window !== 'undefined' && window.eventBoundaryPilotStudyBase) ||
    'https://storage.googleapis.com/dbp-survey-media-b50153f8/event_boundary_pilot/b5a2191546280d05/',
  completion_bonus_usd: 0.80
};
