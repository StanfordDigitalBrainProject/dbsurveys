/* Resolve assets relative to this file on both preview and battery pages. */
var eventBoundaryPilotAssetBase = new URL('.', document.currentScript.src).href;
/* study_base is the one address to set before launch: the folder that holds
   manifest.json, lists.json and clips/, relative to this file or an absolute
   public HTTP(S) address. The default is the synthetic fixture in this folder.
   A local page may set window.eventBoundaryPilotStudyBase first (the private demo does).
   allow_replay shows a "Watch again" button after each clip.
   completion_bonus_usd is the bonus promised in the instructions and on the
   final page; the operator pays it through Prolific from the scoring script's
   bonus list, giving the same amount as --bonus-usd. */
var eventBoundaryPilotSettings = {
  study_base: (typeof window !== 'undefined' && window.eventBoundaryPilotStudyBase) || 'fixture/',
  allow_replay: false,
  completion_bonus_usd: 0.80
};
