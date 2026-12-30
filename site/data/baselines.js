// Scoreboard rows besides your own submission. score = mean fraction found over the 20 structures (0-1);
// found = saddles found in total; null = not run yet. 50,000 force calls per structure, scored by server/app.py, Dec 30 2026.
window.SB_BASELINES = [
  { method: "Sella, residual 0.5", kind: "baseline", score: 0.5619, found: 264 },
  { method: "Localized TS-BFGS dimer", kind: "baseline", score: 0.5428, found: 308 },
  { method: "TS-BFGS dimer", kind: "baseline", score: 0.5347, found: 272 },
  { method: "Sella, default settings", kind: "baseline", score: 0.5036, found: 235 },
  { method: "Sella, SaddleMill settings", kind: "baseline", score: 0.4968, found: 233 },
  { method: "ARTn", kind: "baseline", score: 0.4424, found: 236 },
  { method: "eOn, Lanczos", kind: "baseline", score: 0.3508, found: 113 },
  { method: "eOn, default", kind: "baseline", score: 0.3279, found: 139 }
];
