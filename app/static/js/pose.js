// Which way a folding phone such as the iPhone Duo is being held.
//
// closed, sideways and open get their controls on the right. upright gets bars at the
// top and bottom. Every other device gets an empty pose and keeps the usual layout.

// Stays true while the page is open, because the screen size can be reported late when folding.
let folds = false;

function readPose() {
  // Both displays of a folding phone are wide for their height, unlike other phones,
  // and smaller than any iPad. Safari cannot tell pages about the fold itself yet.
  const [short, long] = [screen.width, screen.height].sort((left, right) => left - right);
  folds ||= matchMedia("(pointer: coarse)").matches && long < 1000 && short / long > 0.62;
  if (!folds) return "";
  // innerWidth grows for a moment while the open layout is still on the closed screen.
  const { clientWidth: width, clientHeight: height } = document.documentElement;
  if (width < 480) return "closed";
  if (width < 640) return "sideways";
  return width > height ? "open" : "upright";
}

const themeColor = document.querySelector('meta[name="theme-color"]');
const usualColor = themeColor?.content;

let pose = "";

export const currentPose = () => pose;

export const hasRail = () => ["closed", "sideways", "open"].includes(pose);

function apply() {
  pose = readPose();
  document.body.dataset.pose = pose;
  document.body.classList.toggle("railed", hasRail());
  // iOS paints its own column beside the page, so it should match the controls.
  if (themeColor) themeColor.content = hasRail() ? getComputedStyle(document.body).getPropertyValue("--side").trim() : usualColor;
}

apply();

export function onPoseChange(callback) {
  addEventListener("resize", () => {
    const before = pose;
    apply();
    if (pose !== before) callback();
  });
}
