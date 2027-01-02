---
description: JavaScript in a theme, who can upload it, what it can do, and two examples.
---

# JavaScript

Most themes need no JavaScript.
Menus, pop-ups and sections that open work with HTML and CSS alone.
Chapisho adds its own scripts for videos, the large view of images and the button that copies code.

For anything else, a theme can bring scripts.

## Who can upload it

Only a superadmin can upload a theme with JavaScript.
First, turn on **Themes may bring code** under **Themes** in the global administration.
Anyone who runs Chapisho alone is a superadmin.

**Settings > Design > Look** shows **Contains JavaScript** beside such a theme.
Everyone who can change the look of the blog can choose it there.

!!! warning "A script can act in the studio"

    Many blogs have the same domain as the studio.
    If you are signed in and open such a blog, a script of the theme can do everything in the studio that you can do.
    Upload only scripts that you wrote or read, or whose author you trust.

    A studio with a domain of its own, such as `studio.example.org`, is out of reach for the scripts of a blog.

The switch counts for uploads.
If you turn it off later, the themes that are there keep their scripts.

## Add a script

Put the file into `assets`, with the ending `.js` or `.mjs`.
Load it in the head of `layout.liquid`:

```htmldjango
<script type="module" src="{{ 'menu.mjs' | asset_url }}"></script>
```

A module runs when the page is there, and it can import other files from `assets`:

```js
import { open } from "./dialog.mjs";
```

To use a library, download it and put it into `assets` too.

Tailwind CSS also finds the classes in your scripts.

## Values from a template

A script is a fixed file, so Liquid does not work in it.
Write the values into `data` attributes:

```htmldjango
<main data-page="{{ template }}" data-loading="{{ 'loading' | t }}">
```

```js
const { page, loading } = document.querySelector("main").dataset;
```

```json
{
    "loading": "Loading …"
}
```

## A switch for light and dark

The theme follows the system of the reader until somebody presses the button.
The browser remembers the choice.

```js title="assets/scheme.js"
const root = document.documentElement;
const system = matchMedia("(prefers-color-scheme: dark)");

const chosen = localStorage.getItem("scheme");
if (chosen) root.dataset.scheme = chosen;

document.addEventListener("click", (event) => {
  if (!event.target.closest(".scheme")) return;

  const present = root.dataset.scheme ?? (system.matches ? "dark" : "light");
  root.dataset.scheme = present === "dark" ? "light" : "dark";
  localStorage.setItem("scheme", root.dataset.scheme);
});
```

Load it in the head, before the styles and without `type="module"`.
The browser then knows the choice before it draws the page, so nothing flashes.

```htmldjango
<script src="{{ 'scheme.js' | asset_url }}"></script>
```

The button belongs into the header:

```htmldjango
<button class="scheme" type="button">{{ 'scheme' | t }}</button>
```

```json
{
    "scheme": "Light or dark"
}
```

These rules work with colours from [`light-dark()`](styles.md#light-and-dark).
Put them at the end of your CSS file.
The last one hides the button from readers without JavaScript.

```css title="assets/scheme.css"
:root[data-scheme="light"] { color-scheme: light; }
:root[data-scheme="dark"] { color-scheme: dark; }
@media (scripting: none) { .scheme { display: none; } }
```

With Tailwind CSS, the variant `dark:` has to know the choice too.
Add this to `tailwind.css`:

```css title="tailwind.css"
@custom-variant dark {
  &:where([data-scheme="dark"], [data-scheme="dark"] *) { @slot; }
  @media (prefers-color-scheme: dark) {
    &:where(:root:not([data-scheme]), :root:not([data-scheme]) *) { @slot; }
  }
}
```

## Older posts on the same page

The link to the older posts leads to a new page.
With this script, a click adds them below the others instead.
It needs the link with `rel="next"` from [`pages.liquid`](first-theme.md#the-list-of-posts), and the class `h-entry` on each post.

```js title="assets/more.mjs"
document.addEventListener("click", async (event) => {
  const link = event.target.closest('a[rel="next"]');
  // With one of these keys, the link opens a new tab.
  if (!link || event.metaKey || event.ctrlKey) return;

  event.preventDefault();
  if (link.ariaBusy) return;
  link.ariaBusy = "true";

  const response = await fetch(link.href).catch(() => null);
  if (!response?.ok) {
    location.href = link.href;
    return;
  }

  const html = await response.text();
  const page = new DOMParser().parseFromString(html, "text/html");
  const last = [...document.querySelectorAll("main .h-entry")].at(-1);
  last.after(...page.querySelectorAll("main .h-entry"));

  const next = page.querySelector('a[rel="next"]');
  if (next) link.href = next.href;
  else link.remove();
  link.ariaBusy = null;
});
```

```htmldjango
<script type="module" src="{{ 'more.mjs' | asset_url }}"></script>
```

Without JavaScript, the link works as before.
If the request fails, the script opens the page of the link.

The scripts of Chapisho do not see posts that come in later.
A video there is a link to its page, and images have no large view.
So this suits a grid of pictures or a list of titles best.

## What the browser refuses

- **Scripts from other servers.** Put the file into `assets`.
- **Scripts in the HTML**, such as `<script>` with code in it, `onclick` or an import map.
- **`eval()`**, which some libraries need.
  Alpine.js has a [build without it](https://alpinejs.dev/advanced/csp).
- **Requests to other servers** with `fetch()`.
  Requests to your own blog work.
- **The attribute `style`** in HTML that a script inserts.
  A line such as `element.style.color = "teal"` works.

The console of the browser names what it refused.

`fetch("/search/?q=tide")` gets the results of the search as a page.
Chapisho answers 60 searches an hour from one address, so do not send one for each letter.
