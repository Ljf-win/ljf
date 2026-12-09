# Pathway patterns — canonical archetypes and common pitfalls

Generic biological knowledge to help type entities and relations correctly on
real cases. ALWAYS subordinate to the actual source material: if the material
says something different, the material wins and the conflict goes to
exceptions. This file contains no case content — only standard domain patterns.

## 1. Receptor → cascade → transcription factor → target gene

Typical chain and typing:

- Ligand (small molecule or secreted protein) → extracellular node.
- Receptor tyrosine kinase / serine-threonine kinase receptor → `receptor`
  node straddling the membrane band.
- Adaptors and kinases (GRB2, SOS, RAF, MEK, ERK; PI3K, AKT) → `protein`
  nodes in cytoplasm; phosphorylation edges between them carry the "P" label.
- PIP3, cAMP, Ca2+, GTP, ATP → `small_molecule` nodes.
- Transcription factors (NF-κB, STAT, SMAD, FOXO) → `protein` in cytoplasm
  that translocates to the nucleus (`transport` edge) where the active complex
  (`complex` node) binds target promoters and `activate`s target genes
  (`gene` nodes, italic).
- Get the direction right: kinase cascade flows receptor → adaptor → kinase →
  kinase → TF. Reversing any edge reverses the claim.

## 2. Negative regulation patterns

- Inhibitory SMADs (SMAD6/7), SOCS, PIAS, phosphatases (PTEN, PP2A), IκB:
  `inhibit` edges onto the target they block. State the TARGET explicitly —
  "SMAD7 inhibits SMAD1/5/8 phosphorylation" is an edge SMAD7 → (the
  phosphorylation step), not SMAD7 → ligand.
- PTEN dephosphorylates PIP3 → draw `modify` (or `convert` PIP3→PIP2), which
  functionally removes the activator: keep BOTH edges explicit instead of one
  vague inhibit.
- Feedback loops: mark `feedback: true`, route the return edge visibly
  outside the main flow, arrowhead in the true direction.

## 3. Ubiquitination / degradation

- E3 ligase `ubiquitinate`s the substrate (edge label "Ub"); ubiquitinated
  substrate is then degraded by the proteasome: add a `transport` edge
  substrate → 26S proteasome (`complex` node) or a `convert` edge
  "substrate → degraded substrate" when the source omits the proteasome.
- Do not draw "ubiquitination" as a plain inhibit: it is a modification edge
  (Ub) whose consequence may be inhibition/degradation stated separately.

## 4. Nuclear translocation and transcription complexes

- Inactive TF (cytoplasm, possibly bound to inhibitor) `transport`s into the
  nucleus upon activation; the active DNA-binding form is a `complex`
  (e.g., NF-κB p50/p65, SMAD1/5/8-SMAD4, AP-1 Jun/Fos) → `activate` edge to
  target `gene`s.
- Keep inhibitor retention separate: "IκB retains NF-κB in the cytoplasm" is
  a `bind` edge IκB–NF-κB (no arrowhead) + the transport edge after release.

## 5. Cell-surface / compartment patterns

- Extracellular top, membrane thin band, cytoplasm middle, nucleus bottom.
- GPCRs: ligand → receptor (`bind`); receptor activates G protein
  (heterotrimeric `complex`); Gαs/Gαi regulate adenylate cyclase → cAMP
  (`small_molecule`).
- Receptor internalization: `transport` edge receptor → endosome
  (`organelle`/compartment band) when the source states it.
- Mitochondrial pathways (apoptosis: BAX/BAK, cytochrome c release):
  cytochrome c `transport` edge mitochondria → cytoplasm; caspases form
  cascades of `activate` edges (pro-caspase → caspase is `convert`).

## 6. Naming pitfalls (top causes of wrong nodes)

- Gene vs protein: *ID1* (italic) is the gene; ID1 is the protein. When the
  source writes "ID1 mRNA" or "expression of ID1", the node is the `gene`;
  when it says "ID1 protein", it is the `protein`. Never merge both into one
  node silently.
- Mouse vs human: mouse genes Id1 (first letter cap, rest lower, italic);
  human genes all-caps italic. Follow the source species.
- Family vs complex: "SMAD1/5/8" as one node is a FAMILY (protein node, list
  members in evidence) only when the source treats them interchangeably; a
  physical complex is a `complex` node with components in evidence.
- Phosphorylated vs unphosphorylated form: usually ONE node per entity with
  the modification shown on the edge ("P"); add a second node (p-SMAD2) only
  when the source uses the two forms as distinct acting entities.
- Pro-forms: pro-caspase-3 → caspase-3 is a `convert` edge (cleavage), not
  activation of a distinct target.

## 7. Chart patterns

- Bar charts: grouped bars for conditions × series; error bars from SD/SE/SEM
  columns stated in the data; y-axis unit from the table header; value labels
  optional but helpful.
- Line charts: time series / dose-response; x = time/dose with units; each
  series one color; legend uses series names verbatim from the data header.
- Scatter: each point = sample; log2 fold change axes common; do NOT invent
  significance stars — copy significance only when the data file states it.
- Values must come from data files / table text with row anchors; a rendered
  figure image is never a value source.

## 8. When the source is silent

- Direction unknown → `bind` without arrowhead, or `unknown` semantics with
  "?", plus an exception. Never guess upstream/downstream.
- Entity stated but compartment silent → place in cytoplasm and record
  uncertainty "compartment_not_stated" in exceptions.
- Interaction stated but mechanism (P/Ub) silent → generic `activate`/
  `inhibit`/`bind`, never invent a modification label.
