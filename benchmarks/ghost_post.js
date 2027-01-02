// SPDX-License-Identifier: AGPL-3.0-or-later
// speed.py sends this to Node in the container of Ghost, and fills in WORDS and PASSWORD.
const http = require("node:http");

let cookie = "";

// fetch() cannot set the header Host, which Ghost compares with its address.
function call(path, body) {
  const headers = {
    "Content-Type": "application/json",
    "X-Forwarded-Proto": "https",
    Host: "ghost.test",
    Origin: "https://ghost.test",
    Cookie: cookie,
  };
  return new Promise((resolve, reject) => {
    const options = { port: 2368, path: `/ghost/api/admin/${path}/`, method: "POST", headers };
    const request = http.request(options, async (response) => {
      let text = "";
      for await (const part of response) text += part;
      if (response.statusCode >= 300) return reject(new Error(`${path}: ${text}`));
      cookie = response.headers["set-cookie"]?.[0].split(";")[0] ?? cookie;
      resolve(text);
    });
    request.on("error", reject);
    request.end(JSON.stringify(body));
  });
}

// Ghost prepares its database first, and answers with 503 until then.
function isReady() {
  return new Promise((resolve) => {
    const headers = { Host: "ghost.test", "X-Forwarded-Proto": "https" };
    const request = http.get({ port: 2368, headers }, (response) => {
      response.resume();
      resolve(response.statusCode === 200);
    });
    request.on("error", () => resolve(false));
  });
}

async function main() {
  for (let n = 0; n < 60 && !(await isReady()); n++) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }

  const password = PASSWORD;
  const email = "ada@example.com";
  const owner = { name: "Ada Example", email, password, blogTitle: "Benchmark" };
  await call("authentication/setup", { setup: [owner] });
  await call("session", { username: email, password });

  const shared = { version: 1, format: "", indent: 0, direction: "ltr" };
  const words = { type: "extended-text", text: WORDS, detail: 0, format: 0, mode: "normal" };
  const paragraph = { type: "paragraph", children: [{ ...words, style: "", version: 1 }], ...shared };
  const lexical = JSON.stringify({ root: { type: "root", children: [paragraph], ...shared } });
  const post = { title: "Hello World", slug: "hello-world", status: "published", lexical };
  await call("posts", { posts: [post] });
  console.log(require("/var/lib/ghost/current/package.json").version);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
