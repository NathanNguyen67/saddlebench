// Scoreboard rows besides your own submission. score = mean fraction found over the 20 structures (0-1);
// found = saddles found in total; null = not run yet. From tools/draftkey/rescored_twins.json, Dec 30 2026.
window.SB_BASELINES = [
  { method: "Sella, residual 0.5", kind: "baseline", score: 0.5558, found: 264 },
  { method: "Localized TS-BFGS dimer", kind: "baseline", score: 0.5472, found: 312 },
  { method: "TS-BFGS dimer", kind: "baseline", score: 0.5338, found: 274 },
  { method: "Sella", kind: "baseline", score: 0.4968, found: 233 },
  { method: "ARTn", kind: "baseline", score: 0.4415, found: 238 },
  { method: "eOn, Lanczos", kind: "baseline", score: 0.3451, found: 112 },
  { method: "eOn, default", kind: "baseline", score: 0.3259, found: 140 }
];
