# SaddleBench

**How many saddle points can your method find?** SaddleBench is a benchmark for saddle-point search methods on Meta's UMA
potential. You start from 20 energy minima of real materials and surfaces, search with a fixed budget of force calls, and
get back how many of the known low-barrier saddles you found.

**[Website: download the minima, upload your saddles, see the scoreboard](https://nathannguyen67.github.io/saddlebench/)**

| | |
|---|---|
| Starting minima | 20 (batteries, solid electrolytes, oxides, metal surfaces with adsorbates) |
| Saddles to find | 952, each connected to its starting minimum with a barrier below 1 eV |
| Budget | 50,000 force calls per structure |
| Potential | UMA `uma-s-1p2` |

## Take part

**1. Download the minima** from the website, or
[directly](https://nathannguyen67.github.io/saddlebench/downloads/saddlebench20_minima.zip). The zip has one extended XYZ
file per structure, with the cell, periodic boundaries and fixed atoms, and `structures.csv` with the UMA task for each one.

**2. Run your search** from each minimum. Save all the saddles you find for a structure in one file with the same name as its
minimum:

```python
from ase.calculators.singlepoint import SinglePointCalculator
from ase.io import read, write
from fairchem.core import FAIRChemCalculator, pretrained_mlip

predictor = pretrained_mlip.get_predict_unit("uma-s-1p2", device="cuda")
minimum = read("saddlebench20_minima/case0001.xyz")
calc = FAIRChemCalculator(predictor, task_name="omat")      # the task from structures.csv

saddles = []
for saddle in my_saddle_search(minimum, calc):              # your method, returning ASE Atoms
    energy = calc.get_potential_energy(saddle)
    saddle.calc = SinglePointCalculator(saddle, energy=energy)   # keep each saddle's own energy
    saddles.append(saddle)
write("case0001.xyz", saddles)
```

UMA needs [`fairchem-core`](https://github.com/facebookresearch/fairchem) and access to the model on
[Hugging Face](https://huggingface.co/facebook/UMA).

**3. Score.** Drop the files on the website, or send them from a terminal:

```sh
curl -F "files=@case0001.xyz" -F "files=@case0002.xyz" https://saddlebench-scorer.onrender.com/score
```

The reply gives, for each structure, the number of frames read, saddles found (`found` of `total`) and rate coverage
(`rate`). Files that could not be scored are listed with the reason under `_meta.problems`. The server sleeps when nobody
uses it, so the first request can take about a minute. One upload can hold up to 60 MB, 30 MB per file and 5,000 frames per
structure.

## Rules

- **Search:** start from the minimum you are given and use `uma-s-1p2` with the task listed for the structure. Any method is
  fine: single-ended, double-ended, machine learning, or a mix.
- **Budget:** at most 50,000 energy-and-force evaluations per structure, counting every call. A full Hessian counts as
  6*N* + 1 calls, where *N* is the number of atoms free to move, however you compute it.
- **Submission:** one extended XYZ file per structure, one frame per saddle. Keep the atom order and the cell of the minimum.
  A structure without a file counts as nothing found.

## Scoring

- **Reference saddles:** every known saddle that leads from the starting minimum to a different minimum, with a barrier below
  1 eV on `uma-s-1p2`. Not included: saddles that are almost flat, have both barriers below 0.025 eV, shift atoms onto their
  own periodic copies, or have a molecule that has left the surface. Symmetric copies and near-identical twins count as one
  saddle, and finding any of them counts.
- **Found:** one of your frames lies within 0.20 Å of the reference saddle: after removing rigid drift, no atom is further
  than 0.20 Å from its position in the reference.
- **Near matches:** a frame that matches nothing this way still finds the closest reference saddle if it lies within 0.50 Å
  and its barrier agrees within 5 meV. This needs the UMA energy in your file. A frame closer to the starting minimum than to
  the saddle only counts if its barrier agrees.
- **Score:** the fraction of reference saddles found, averaged over the 20 structures. Frames that match nothing do not lower
  it.
- **Rate coverage:** the same average, with each saddle weighted by exp(−barrier / *k*<sub>B</sub>*T*) at 423 K, so missing
  the lowest barrier costs the most. It is shown beside the score and is not used for the ranking.

The reference saddles are kept on the scoring server and are not published, so that nobody can tune a method to them. The
list holds the saddles known so far; it may not be complete.

## This repository

| Folder | What it holds |
|---|---|
| [`site/`](site) | The website, including the starting minima and the scoreboard data |
| [`server/`](server) | The scoring server behind the Score button |
| [`saddlebench/`](saddlebench) | The Python package with the geometry matching that the server uses |
| [`docs/`](docs) | Notes on an [earlier, larger benchmark](docs/CAMPAIGN_REFERENCES.md) and its local command-line scorer |
