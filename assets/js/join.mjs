// SPDX-License-Identifier: AGPL-3.0-or-later
// Puts the token of an invitation link into the form that joins with an existing account.
import { takeToken } from "../ithibati/passkeys.mjs";

const { token } = document.querySelector("[data-join]").elements;
const fill = () => (token.value = takeToken());

fill();
// A second link opened in the same tab changes only the fragment, which loads no page.
window.addEventListener("hashchange", fill);
