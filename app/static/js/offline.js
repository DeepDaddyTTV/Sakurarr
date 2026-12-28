// The page shown when Sakurarr cannot be reached.

import { hasRail, onPoseChange } from "./pose.js";

const rail = document.getElementById("rail");
const showRail = () => (rail.hidden = !hasRail());

showRail();
onPoseChange(showRail);
document.getElementById("retry").addEventListener("click", () => location.reload());
addEventListener("online", () => location.reload());
