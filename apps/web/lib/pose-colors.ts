// Pose colours for the 3D viewer and its legend, best rank first.
//
// Okabe–Ito hues: distinguishable with common colour-vision deficiencies and
// none of them close to the teal-green Mol* uses for the first protein chain,
// so a ligand never disappears into the cartoon. Kept free of Mol* imports so
// server-rendered components can use it.
export const POSE_COLORS = [
  "#D55E00", // vermillion
  "#0072B2", // blue
  "#CC79A7", // reddish purple
  "#E69F00", // orange
  "#56B4E9", // sky blue
] as const;
