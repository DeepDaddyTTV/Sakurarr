// The sign-in page.

const PROBLEMS = {
  wrong: "Incorrect username or password",
  wait: "Too many wrong tries. Wait 5 minutes and try again.",
};

const form = document.getElementById("signIn");
const problem = document.getElementById("problem");
const forgot = document.getElementById("forgot");
const help = document.getElementById("forgotHelp");

const message = PROBLEMS[new URLSearchParams(location.search).get("error")];
if (message) {
  problem.textContent = message;
  problem.hidden = false;
}

// Return to the page that asked for the sign-in.
form.action = `/login${location.hash}`;

forgot.addEventListener("click", () => {
  help.hidden = !help.hidden;
  forgot.setAttribute("aria-expanded", String(!help.hidden));
});
