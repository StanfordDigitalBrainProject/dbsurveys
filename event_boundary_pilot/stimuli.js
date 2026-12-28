/* Resolve assets relative to this file on both preview and battery pages. */
var eventBoundaryPilotAssetBase = new URL('.', document.currentScript.src).href;
/* study_base is the folder that holds manifest.json, lists.json and clips/,
   relative to this file or an absolute public HTTP(S) address. It points at the
   current build in the public survey media bucket; each new build gets a folder
   of its own, named by its build_id. The synthetic study in fixture/ is for tests.
   A local page may set window.eventBoundaryPilotStudyBase first (the private demo does).
   completion_bonus_usd is the bonus promised in the instructions and on the
   final page. The operator pays it after approving submissions: on dbdeploy with
   `dbdeploy bonus prepare` and `dbdeploy bonus pay`, at the study file's [bonus]
   amount_cents; for an export that carries Prolific IDs, from the scoring
   script's bonus list, at --bonus-usd. Both must match this amount. */
var eventBoundaryPilotSettings = {
  study_base: (typeof window !== 'undefined' && window.eventBoundaryPilotStudyBase) ||
    'https://storage.googleapis.com/dbp-survey-media-b50153f8/event_boundary_pilot/b5a2191546280d05/',
  completion_bonus_usd: 0.80
};
