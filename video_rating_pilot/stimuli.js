/* Resolve assets relative to this file on both preview and battery pages. */
var videoRatingPilotAssetBase = new URL('.', document.currentScript.src).href;
// The study manifest is prediction-free; its base_url is the one media address to set.
// The CC BY test fixture is pool.json/lists.json in this folder.
var videoRatingPilotSettings = { manifest: 'study/pool.json', lists: 'study/lists.json' };
